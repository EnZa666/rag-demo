<#
.SYNOPSIS
  Build origin/master on Cloud Build and deploy THAT build's image digest to Cloud Run (PER-44).

.DESCRIPTION
  Stops at the first failed step. In order:
    1. gcloud and git are on the PATH (nothing else runs if they are not);
    2. the working tree is clean (no changes, no untracked files) and HEAD is the
       latest origin/master (after git fetch);
    3. the gcloud account, project and the service's current revision are readable;
    4. gcloud builds submit --async, with _BUILD_COMMIT=<HEAD>, and the ID of THIS
       build; waits for it, deletes THIS build's source upload from Cloud Storage
       (whatever the outcome), and stops unless its status is SUCCESS;
    5. the digest comes from that build (gcloud builds describe <id>), never from
       gcloud builds list --limit=1 or the moving :latest tag;
    6. gcloud run deploy --image <image>@<digest> only, so the service keeps its
       env vars (no secret is passed or printed);
    7. a NEW revision is Ready, serves 100% of traffic and runs that digest, and
       GET /health reports the commit that was built;
    8. only then, deletes every other image in the repository (PER-58), so storage
       stays in the free tier (0.5 GB holds one ~336 MB image). The previous
       revision's image is gone afterwards: roll back by reverting on master and
       deploying again. A failed cleanup is a WARNING; the deploy still succeeded.

  Run it from a clean clone or worktree at origin/master, never from a checkout
  with work in progress (see docs/runbooks/cloud-run-auth-rollout.md, section 12).

  -DryRun runs every check in 1-3 and prints the commands it would run, without
  building, deploying or deleting anything.

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\deploy.ps1 -DryRun
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\deploy.ps1
#>
[CmdletBinding()]
param(
    [string]$Project = "",
    [string]$Region = "us-central1",
    [string]$Service = "rag-demo",
    [switch]$DryRun,
    [int]$PollSeconds = 10,
    [int]$BuildTimeoutMinutes = 30,
    [int]$HealthTimeoutSeconds = 180
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"

$TerminalBuildStatuses = @("SUCCESS", "FAILURE", "INTERNAL_ERROR", "TIMEOUT", "CANCELLED", "EXPIRED")

function Write-Step([string]$Message) {
    Write-Host ""
    Write-Host "==> $Message"
}

function Stop-Deploy([string]$Message) {
    throw "STOPPED: $Message"
}

function Invoke-Native {
    <#
      Run an executable; return its stdout lines. Its stderr is shown as is.
      Throws when the exit code is not 0, so the script stops at the first failure.
      ErrorActionPreference is Continue here because Windows PowerShell 5.1 turns
      native stderr lines into error records, and progress text on stderr
      (gcloud prints a lot) must not stop the script; the exit code decides.
    #>
    param([Parameter(Mandatory = $true)][string]$Exe, [string[]]$Arguments = @())
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $lines = & $Exe @Arguments 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    $stdout = @()
    foreach ($line in @($lines)) {
        if ($line -is [System.Management.Automation.ErrorRecord]) {
            [Console]::Error.WriteLine($line.ToString())
        } else {
            $stdout += [string]$line
        }
    }
    if ($code -ne 0) {
        $name = Split-Path -Leaf $Exe
        $first = ""
        if ($Arguments.Count -gt 0) { $first = " " + (($Arguments | Select-Object -First 3) -join " ") }
        Stop-Deploy "'$name$first' failed with exit code $code."
    }
    return ,$stdout
}

function Invoke-Gcloud([string[]]$Arguments) {
    return Invoke-Native -Exe $script:Gcloud -Arguments $Arguments
}

function Invoke-Git([string[]]$Arguments) {
    return Invoke-Native -Exe $script:Git -Arguments (@("-C", $script:RepoRoot) + $Arguments)
}

function Get-OneLine([string[]]$Lines) {
    $text = (@($Lines) | Where-Object { $_ -ne $null -and $_.Trim() -ne "" }) -join "`n"
    return $text.Trim()
}

function Get-ServiceRevision {
    # Always with --format: a bare 'services describe' prints every env var VALUE.
    return Get-OneLine (Invoke-Gcloud @("run", "services", "describe", $Service, "--region", $Region,
        "--format=value(status.latestReadyRevisionName)"))
}

function Write-CleanupWarning([string]$Message) {
    $script:CleanupWarnings += $Message
    Write-Host "WARNING: $Message"
}

function Remove-BuildSource([string]$BuildId) {
    <#
      Delete the source tarball THIS build uploaded (PER-58). The bucket is in the
      US multi-region, which is not free-tier storage. Never throws: a failure is
      a warning, because the build and deploy do not depend on it.
    #>
    try {
        $json = (Invoke-Gcloud @("builds", "describe", $BuildId, "--format=json(source.storageSource)")) -join "`n"
        $src = $json | ConvertFrom-Json
        $bucket = ""; $object = ""
        if ($null -ne $src -and $null -ne $src.PSObject.Properties["source"] -and
            $null -ne $src.source.PSObject.Properties["storageSource"]) {
            $ss = $src.source.storageSource
            # Strict mode: read only properties that exist.
            if ($null -ne $ss -and $null -ne $ss.PSObject.Properties["bucket"]) { $bucket = [string]$ss.bucket }
            if ($null -ne $ss -and $null -ne $ss.PSObject.Properties["object"]) { $object = [string]$ss.object }
        }
        if ($bucket -eq "" -or $object -eq "") {
            Write-CleanupWarning "build $BuildId lists no source upload; nothing deleted from Cloud Storage."
            return
        }
        $null = Invoke-Gcloud @("storage", "rm", "gs://$bucket/$object", "--quiet")
        Write-Host "Deleted the build's source upload gs://$bucket/$object"
    } catch {
        Write-CleanupWarning "could not delete the source upload of build ${BuildId}: $($_.Exception.Message)"
    }
}

function Remove-OldImages([string]$Image, [string]$Keep) {
    <#
      Delete every image in the repository except $Keep, the digest that now
      serves 100% (PER-58). Uses 'gcloud artifacts versions delete --async' and
      never waits for it. On 2026-11-30 'docker images delete' made
      gcloud report PERMISSION_DENIED on the operation even for a project Owner,
      and its --async requests sat for minutes. The registry's listings lag
      behind deletes, so a version listed but already deleted answers "not
      found": that counts as deleted. Never throws.
    #>
    # $Image is <location>-docker.pkg.dev/<project>/<repository>/<package>.
    $parts = $Image.Split("/")
    $location = $parts[0] -replace "-docker\.pkg\.dev$", ""
    $repoArgs = @("--package=$($parts[3])", "--repository=$($parts[2])", "--location=$location")
    try {
        $versions = @(Invoke-Gcloud (@("artifacts", "versions", "list") + $repoArgs + @("--format=value(name.basename())")) |
            ForEach-Object { $_.Trim() } | Where-Object { $_ -ne "" })
    } catch {
        Write-CleanupWarning "could not list the images in ${Image}: $($_.Exception.Message)"
        return
    }
    if ($versions -notcontains $Keep) {
        # The live digest must be in the list, or this is not the repo we think.
        Write-CleanupWarning "$Keep is not listed in $Image; no image was deleted."
        return
    }
    $deleted = 0
    foreach ($v in $versions) {
        if ($v -eq $Keep) { continue }
        if ($v -notmatch "^sha256:[0-9a-f]{64}$") {
            Write-CleanupWarning "skipped unexpected image version '$v'."
            continue
        }
        $previous = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            $text = (& $script:Gcloud (@("artifacts", "versions", "delete", $v) + $repoArgs +
                @("--delete-tags", "--quiet", "--async")) 2>&1 | ForEach-Object { $_.ToString() }) -join "`n"
            $code = $LASTEXITCODE
        } finally {
            $ErrorActionPreference = $previous
        }
        if ($code -eq 0 -or $text -match "\bversion\b.*was not found") {
            $deleted += 1
        } else {
            $last = ($text -split "`n" | Where-Object { $_.Trim() -ne "" } | Select-Object -Last 1)
            Write-CleanupWarning "could not delete $Image@${v}: $last"
        }
    }
    Write-Host "Kept $Keep; requested deletion of $deleted older image(s)."
}

$script:RevisionBefore = ""
$script:Deployed = $false
$script:CleanupWarnings = @()

try {
    # 1. Tools. Nothing runs before this check.
    Write-Step "Checking gcloud and git are on the PATH"
    $gcloudCommand = Get-Command gcloud -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -eq $gcloudCommand) {
        Stop-Deploy ("gcloud is not on the PATH, so nothing was built or deployed. Install the Google " +
            "Cloud SDK or add its bin folder to the PATH (usually " +
            "%LOCALAPPDATA%\Google\Cloud SDK\google-cloud-sdk\bin), open a NEW terminal, and run " +
            "'gcloud --version' to check.")
    }
    $script:Gcloud = $gcloudCommand.Source
    $gitCommand = Get-Command git -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -eq $gitCommand) {
        Stop-Deploy "git is not on the PATH."
    }
    $script:Git = $gitCommand.Source
    Write-Host "gcloud: $($script:Gcloud)"

    # 2. The tree is clean and is exactly the latest origin/master.
    $script:RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
    $top = Get-OneLine (Invoke-Git @("rev-parse", "--show-toplevel"))
    if ((Resolve-Path $top).Path -ne $script:RepoRoot) {
        Stop-Deploy "$PSCommandPath is not in the root of its git checkout ($top)."
    }
    Write-Step "Checking $($script:RepoRoot) is clean and at the latest origin/master"
    $null = Invoke-Git @("fetch", "--quiet", "origin", "master")
    $dirty = Get-OneLine (Invoke-Git @("status", "--porcelain", "--untracked-files=all"))
    if ($dirty -ne "") {
        Stop-Deploy ("the working tree is not clean; gcloud builds submit would upload these changes:`n" +
            $dirty + "`nBuild from a fresh clone or worktree at origin/master instead.")
    }
    $head = Get-OneLine (Invoke-Git @("rev-parse", "HEAD"))
    $master = Get-OneLine (Invoke-Git @("rev-parse", "origin/master"))
    if ($head -ne $master) {
        Stop-Deploy ("HEAD is $head but the latest origin/master is $master. Deploy only the latest " +
            "origin/master: 'git checkout --detach origin/master' in a clean clone or worktree.")
    }
    if ($head -notmatch "^[0-9a-f]{40}$") {
        Stop-Deploy "unexpected commit id '$head'."
    }
    Write-Host "Commit: $head (origin/master)"

    # 3. Who and where.
    Write-Step "Checking the gcloud account, project and service"
    $account = Get-OneLine (Invoke-Gcloud @("auth", "list", "--filter=status:ACTIVE", "--format=value(account)"))
    if ($account -eq "") {
        Stop-Deploy "no active gcloud account. Run 'gcloud auth login' first."
    }
    if ($Project -eq "") {
        $Project = Get-OneLine (Invoke-Gcloud @("config", "get-value", "project"))
    }
    if ($Project -notmatch "^[a-z][a-z0-9-]{4,28}[a-z0-9]$") {
        Stop-Deploy "no valid project ('$Project'). Pass -Project <PROJECT_ID> or run 'gcloud config set project <PROJECT_ID>'."
    }
    $env:CLOUDSDK_CORE_PROJECT = $Project   # this process only
    # The registry is fixed by cloudbuild.yaml (us-central1), whatever -Region
    # the service runs in; the two must name the same image.
    $Image = "us-central1-docker.pkg.dev/$Project/rag-demo/app"
    $script:RevisionBefore = Get-ServiceRevision
    if ($script:RevisionBefore -eq "") {
        Stop-Deploy "could not read the current revision of service '$Service' in $Region."
    }
    $url = Get-OneLine (Invoke-Gcloud @("run", "services", "describe", $Service, "--region", $Region,
        "--format=value(status.url)"))
    if ($url -notmatch "^https?://") {
        Stop-Deploy "could not read the URL of service '$Service' ('$url')."
    }
    Write-Host "Account:  $account"
    Write-Host "Project:  $Project"
    Write-Host "Service:  $Service ($Region), now on revision $($script:RevisionBefore)"
    Write-Host "URL:      $url"
    Write-Host "Image:    $Image"

    $submitArgs = @("builds", "submit", "--config", "cloudbuild.yaml",
        "--substitutions=_BUILD_COMMIT=$head", "--async", "--format=value(id)", "--quiet", ".")
    if ($DryRun) {
        Write-Step "Dry run: every check passed. Nothing was built or deployed. Would run, in $($script:RepoRoot):"
        Write-Host "  gcloud $($submitArgs -join ' ')"
        Write-Host "  gcloud builds describe <BUILD_ID> --format=value(status)        (until done; must be SUCCESS)"
        Write-Host "  gcloud storage rm gs://<BUCKET>/<OBJECT> --quiet                 (this build's source upload)"
        Write-Host "  gcloud builds describe <BUILD_ID> --format=json(results.images,substitutions)"
        Write-Host "  gcloud run deploy $Service --region $Region --image $Image@<DIGEST> --quiet"
        Write-Host "  then check: a new revision (not $($script:RevisionBefore)) serves 100%, and $url/health reports commit $head"
        Write-Host "  then, for every other image: gcloud artifacts versions delete <OLD_DIGEST> --package=app --repository=rag-demo --location=us-central1 --delete-tags --quiet --async"
        exit 0
    }

    # 4. Build, and keep THIS build's ID.
    Write-Step "Submitting the build of $head"
    Push-Location $script:RepoRoot
    try {
        $buildId = Get-OneLine (Invoke-Gcloud $submitArgs)
    } finally {
        Pop-Location
    }
    if ($buildId -notmatch "^[0-9a-f-]{20,}$") {
        Stop-Deploy "gcloud builds submit did not return a build ID (got '$buildId')."
    }
    Write-Host "Build ID: $buildId"
    $logUrl = ""
    try {
        $logUrl = Get-OneLine (Invoke-Gcloud @("builds", "describe", $buildId, "--format=value(logUrl)"))
        if ($logUrl -ne "") { Write-Host "Build log: $logUrl" }

        $deadline = (Get-Date).AddMinutes($BuildTimeoutMinutes)
        $status = ""
        while ($true) {
            $status = Get-OneLine (Invoke-Gcloud @("builds", "describe", $buildId, "--format=value(status)"))
            Write-Host "  build status: $status"
            if ($TerminalBuildStatuses -contains $status) { break }
            if ((Get-Date) -gt $deadline) {
                Stop-Deploy "build $buildId still '$status' after $BuildTimeoutMinutes minutes. Nothing was deployed."
            }
            Start-Sleep -Seconds $PollSeconds
        }
        if ($status -ne "SUCCESS") {
            Stop-Deploy "build $buildId ended with status $status. Nothing was deployed. Log: $logUrl"
        }
    } finally {
        # Whatever happened to the build (ended, timed out, a poll failed), its
        # source upload is no longer needed (PER-58). Never throws.
        Remove-BuildSource $buildId
    }

    # 5. The digest of THIS build's image.
    $buildJson = (Invoke-Gcloud @("builds", "describe", $buildId, "--format=json(results.images,substitutions)")) -join "`n"
    $build = $buildJson | ConvertFrom-Json
    $builtCommit = ""
    if ($null -ne $build.PSObject.Properties["substitutions"] -and $null -ne $build.substitutions.PSObject.Properties["_BUILD_COMMIT"]) {
        $builtCommit = [string]$build.substitutions._BUILD_COMMIT
    }
    if ($builtCommit -ne $head) {
        Stop-Deploy "build $buildId was made with _BUILD_COMMIT='$builtCommit', not $head. Nothing was deployed."
    }
    $digest = ""
    if ($null -ne $build.PSObject.Properties["results"]) {
        foreach ($img in @($build.results.images)) {
            if ($null -ne $img -and [string]$img.name -eq "${Image}:latest") { $digest = [string]$img.digest }
        }
    }
    if ($digest -notmatch "^sha256:[0-9a-f]{64}$") {
        Stop-Deploy "build $buildId lists no digest for ${Image}:latest (got '$digest'). Nothing was deployed."
    }
    Write-Host "Digest: $digest (from build $buildId)"

    # 6. Deploy that digest. --image only: existing env vars stay as they are.
    Write-Step "Deploying $Image@$digest to $Service"
    $null = Invoke-Gcloud @("run", "deploy", $Service, "--region", $Region, "--image", "$Image@$digest", "--quiet")
    $script:Deployed = $true

    # 7. A new revision serves 100%, runs that digest, and /health shows the commit.
    Write-Step "Checking the new revision"
    $revision = Get-ServiceRevision
    if ($revision -eq "" -or $revision -eq $script:RevisionBefore) {
        Stop-Deploy "no new Ready revision: the latest is still '$revision'."
    }
    $trafficJson = (Invoke-Gcloud @("run", "services", "describe", $Service, "--region", $Region,
        "--format=json(status.traffic)")) -join "`n"
    $traffic = $trafficJson | ConvertFrom-Json
    $percent = 0
    foreach ($t in @($traffic.status.traffic)) {
        if ($null -ne $t -and $null -ne $t.PSObject.Properties["revisionName"] -and $t.revisionName -eq $revision -and $null -ne $t.PSObject.Properties["percent"]) {
            $percent += [int]$t.percent
        }
    }
    if ($percent -ne 100) {
        Stop-Deploy ("new revision $revision serves $percent% of traffic, not 100% (traffic may be pinned " +
            "to an older revision). Check it, then: gcloud run services update-traffic $Service --region $Region --to-latest")
    }
    $runningImage = Get-OneLine (Invoke-Gcloud @("run", "revisions", "describe", $revision, "--region", $Region,
        "--format=value(status.imageDigest)"))
    if (-not $runningImage.EndsWith("@$digest")) {
        Stop-Deploy "revision $revision runs '$runningImage', not $digest."
    }
    Write-Host "Revision $revision serves 100% and runs $digest"

    Write-Step "Checking $url/health reports commit $head"
    try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch { }
    $healthDeadline = (Get-Date).AddSeconds($HealthTimeoutSeconds)
    $reported = ""
    while ($true) {
        try {
            $health = Invoke-RestMethod -Uri "$url/health" -Method Get -TimeoutSec 30
            if ($null -ne $health.PSObject.Properties["commit"]) { $reported = [string]$health.commit }
        } catch {
            $reported = "(no answer: $($_.Exception.Message))"
        }
        if ($reported -eq $head) { break }
        if ((Get-Date) -gt $healthDeadline) {
            Stop-Deploy "/health reports commit '$reported', expected $head."
        }
        Start-Sleep -Seconds ([Math]::Max($PollSeconds, 1))
    }
    $topK = ""
    if ($null -ne $health.PSObject.Properties["retrieval"]) { $topK = [string]$health.retrieval.top_k }

    # 8. Every check passed: keep only the live image (free tier, PER-58).
    Write-Step "Deleting every image except $digest (free tier keeps one)"
    Remove-OldImages $Image $digest

    Write-Step "Deployed"
    Write-Host "Commit:    $head"
    Write-Host "Build:     $buildId"
    Write-Host "Digest:    $digest"
    Write-Host "Revision:  $($script:RevisionBefore) -> $revision (100% of traffic)"
    Write-Host "/health:   commit $reported, retrieval.top_k $topK"
    Write-Host "Rollback:  the previous image was deleted to stay in the free tier, so revision"
    Write-Host "           $($script:RevisionBefore) cannot serve again. Revert the change on master and run this script again."
    if ($script:CleanupWarnings.Count -gt 0) {
        Write-Host ""
        Write-Host "WARNING: the deploy succeeded, but $($script:CleanupWarnings.Count) cleanup step(s) failed (see above)."
        Write-Host "         Storage may now be over the free tier; delete the leftovers by hand."
    }
    exit 0
} catch {
    [Console]::Error.WriteLine("")
    [Console]::Error.WriteLine($_.Exception.Message)
    if ($script:Deployed -and $script:RevisionBefore -ne "") {
        [Console]::Error.WriteLine("The deploy ran but its checks failed. To go back to the previous revision:")
        [Console]::Error.WriteLine("  gcloud run services update-traffic $Service --region $Region --to-revisions=$($script:RevisionBefore)=100")
    }
    exit 1
}
