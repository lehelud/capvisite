-- Optionnel : recherche sémantique si le fournisseur du LLM expose des embeddings (même LLM_BASE_URL).
-- Sinon, rester sur la recherche plein texte française (rag.documents.tsv).
CREATE EXTENSION IF NOT EXISTS vector;

ALTER TABLE rag.documents ADD COLUMN IF NOT EXISTS embedding vector(1024);   -- adapter à la dimension du modèle
CREATE INDEX IF NOT EXISTS documents_embedding_idx ON rag.documents USING hnsw (embedding vector_cosine_ops);

CREATE OR REPLACE VIEW agent.documents WITH (security_barrier) AS
SELECT d.doc_id, d.id_compte, c.siren, d.type, d.date, d.titre, d.contenu, d.tsv, d.embedding
FROM rag.documents d
LEFT JOIN crm.comptes c USING (id_compte)
WHERE d.type = 'fiche_offre' OR c.id_compte IN (SELECT id_compte FROM app.perimetre);
GRANT SELECT ON agent.documents TO capvisite_agent, capvisite_app;
