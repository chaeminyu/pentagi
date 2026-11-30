-- Read-only export of one ARTEX task as a single JSON object (the "raw" input of
-- ingest/artex.py). Pure SELECT; run it in a read-only session:
--   PGOPTIONS="-c default_transaction_read_only=on" psql -At -v task_id=9 -f artex_export.sql
-- The live path (ingest.artex.fetch_raw) runs the same query through psycopg2.
SELECT json_build_object(
  'source', 'artex',
  'task', (SELECT row_to_json(t) FROM (
      SELECT t.id, t.name, t.description, t.goal, t.status, t.exploration_id,
             t.first_run_at, t.completed_at, t.created_at, c.name AS company
      FROM tasks t LEFT JOIN companies c ON c.id = t.company_id
      WHERE t.id = :task_id) t),
  'llm_model', (SELECT p.model FROM tasks t JOIN llm_profiles p
                ON p.id = COALESCE(t.active_llm_profile_id, t.llm_profile_id)
                WHERE t.id = :task_id),
  'nodes', COALESCE((SELECT json_agg(n ORDER BY n.id) FROM (
      SELECT id, kind, payload, state, origin, owner, created_at, completed_at
      FROM exploration_nodes
      WHERE exploration_id = (SELECT exploration_id FROM tasks WHERE id = :task_id)
        AND kind IN ('goal','intent','fact','finding')) n), '[]'::json),
  'edges', COALESCE((SELECT json_agg(e ORDER BY e.src_id, e.dst_id) FROM (
      SELECT src_id, dst_id, rel FROM exploration_edges
      WHERE exploration_id = (SELECT exploration_id FROM tasks WHERE id = :task_id)) e), '[]'::json),
  'findings', COALESCE((SELECT json_agg(f ORDER BY f.id) FROM (
      SELECT id, node_id, vulnclass, name, severity, summary, evidence, worker,
             asset_ids, status, report, created_at
      FROM findings WHERE task_id = :task_id) f), '[]'::json),
  'traffic', COALESCE((SELECT json_agg(x ORDER BY x.finding_id, x.position) FROM (
      SELECT b.id, b.finding_id, b.role, b.note, b.position,
             s.method, s.url, s.status, s.content_type, s.req_head, s.resp_head
      FROM finding_traffic_bindings b
      JOIN traffic_evidence_snapshots s ON s.id = b.snapshot_id
      WHERE b.finding_id IN (SELECT id FROM findings WHERE task_id = :task_id)) x), '[]'::json),
  'activity', COALESCE((SELECT json_agg(a ORDER BY a.id) FROM (
      SELECT id, node_id, worker, kind, tool, tool_use_id, is_error, summary,
             left(detail, 50000) AS detail, created_at
      FROM activity
      WHERE exploration_id = (SELECT exploration_id FROM tasks WHERE id = :task_id)
        AND kind IN ('tool_use','tool_result','text')) a), '[]'::json),
  'assets', COALESCE((SELECT json_agg(a ORDER BY a.id) FROM (
      SELECT id, type, domain, root_domain, ip, port, url, service_type, service_name,
             status_code, page_title, technologies, method, open_ports
      FROM assets WHERE :task_id = ANY(task_ids)) a), '[]'::json),
  'scope', COALESCE((SELECT json_agg(s ORDER BY s.id) FROM (
      SELECT id, kind, domain, net::text AS net, value FROM task_scope
      WHERE task_id = :task_id) s), '[]'::json)
);
