-- Add database-backed document content.
-- Safe for existing rows: historical metadata remains, but old files are not recoverable
-- if they only existed on Vercel's ephemeral filesystem.
ALTER TABLE documents
ADD COLUMN IF NOT EXISTS file_data BYTEA;
