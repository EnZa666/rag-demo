-- Run once against Supabase before first ingestion.
-- Enable the pgvector extension first (Supabase does this by default).
--
-- Schema matches what LangChain's SupabaseVectorStore expects:
--   content   → page_content
--   metadata  → JSONB blob (doc_id, corpus_id, section_title, etc.)
--   embedding → vector column

CREATE EXTENSION IF NOT EXISTS vector;

DROP TABLE IF EXISTS chunks;

CREATE TABLE chunks (
    id        BIGSERIAL PRIMARY KEY,
    content   TEXT,
    metadata  JSONB,
    embedding vector(1024)
);

CREATE INDEX ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX ON chunks USING gin (metadata);

-- RPC function used by SupabaseVectorStore for similarity search with metadata filter.
-- The filter argument matches on metadata->>'corpus_id' when provided.
CREATE OR REPLACE FUNCTION match_chunks(
    query_embedding vector(1024),
    match_count     int,
    filter          jsonb DEFAULT '{}'::jsonb
)
RETURNS TABLE (
    id         bigint,
    content    text,
    metadata   jsonb,
    similarity float
)
LANGUAGE plpgsql
AS $$
BEGIN
    RETURN QUERY
    SELECT
        c.id,
        c.content,
        c.metadata,
        1 - (c.embedding <=> query_embedding) AS similarity
    FROM chunks c
    WHERE
        (filter = '{}'::jsonb OR c.metadata @> filter)
    ORDER BY c.embedding <=> query_embedding
    LIMIT match_count;
END;
$$;
