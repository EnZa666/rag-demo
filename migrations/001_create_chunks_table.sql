-- Run once against Supabase before first ingestion.
-- Enable the pgvector extension first (Supabase does this by default).

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS chunks (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    doc_id          TEXT NOT NULL,
    corpus_id       TEXT NOT NULL,
    source_filename TEXT NOT NULL,
    section_title   TEXT NOT NULL,
    chunk_index     INT NOT NULL,
    content         TEXT NOT NULL,
    embedding       vector(768) NOT NULL
);

CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw
    ON chunks USING hnsw (embedding vector_cosine_ops);

CREATE INDEX IF NOT EXISTS chunks_corpus_id_idx
    ON chunks (corpus_id);

-- RPC function used by SupabaseVectorStore for similarity search with metadata filter
CREATE OR REPLACE FUNCTION match_chunks(
    query_embedding vector(768),
    match_count     int,
    filter          jsonb DEFAULT '{}'::jsonb
)
RETURNS TABLE (
    id              uuid,
    content         text,
    metadata        jsonb,
    similarity      float
)
LANGUAGE plpgsql
AS $$
BEGIN
    RETURN QUERY
    SELECT
        c.id,
        c.content,
        jsonb_build_object(
            'doc_id',          c.doc_id,
            'corpus_id',       c.corpus_id,
            'source_filename', c.source_filename,
            'section_title',   c.section_title,
            'chunk_index',     c.chunk_index
        ) AS metadata,
        1 - (c.embedding <=> query_embedding) AS similarity
    FROM chunks c
    WHERE
        (filter->>'corpus_id' IS NULL OR c.corpus_id = filter->>'corpus_id')
    ORDER BY c.embedding <=> query_embedding
    LIMIT match_count;
END;
$$;
