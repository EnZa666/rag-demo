-- LangGraph PostgreSQL checkpointer tables.
-- Generated from langgraph-checkpoint-postgres source (do not hand-author).
-- Run once against Supabase before first agent invocation.
-- Requires SUPABASE_DB_URL (direct psycopg connection string — not the REST API URL).
--
-- Alternative: call PostgresSaver.setup() in Python:
--   from langgraph.checkpoint.postgres import PostgresSaver
--   with PostgresSaver.from_conn_string(SUPABASE_DB_URL) as saver:
--       saver.setup()

-- The application calls PostgresSaver.setup() on startup (see src/api/app.py),
-- so running this file manually is optional — it is kept here for reference
-- and for running against Supabase SQL editor if needed.

-- These statements are intentionally left as comments because the exact
-- schema is version-dependent and must be generated from the installed package.
-- The app's lifespan handler calls checkpointer.setup() which runs the
-- correct DDL for the installed version automatically.

SELECT 'Run PostgresSaver.setup() from Python, or let the app run it at startup.' AS note;
