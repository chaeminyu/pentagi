"""CLI entry for the report agent.

Full pipeline (needs DB + LLM env; run on the EC2-side / your own env):
    PGPASSWORD=... LLM_API_KEY=... python cli.py --flow-id 3 --output output/kgc.docx

Render only, from a findings JSON (no DB/LLM; used for layout iteration):
    python cli.py --input fixtures/sample_findings.json --output output/sample.docx
"""

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _attach_evidence(bundle, doc):
    """Collect evidence screenshots from EVIDENCE_DIR and attach them to findings
    (unmatched ones go to an appendix). No-op when EVIDENCE_DIR is unset."""
    evdir = os.getenv("EVIDENCE_DIR")
    if not evdir:
        return
    from assemble import attach_evidence_images, evidence_dirs_for_flow
    dirs = evidence_dirs_for_flow(evdir, bundle.get("flow_id"))
    unmatched = attach_evidence_images(bundle, doc.get("findings", []), dirs)
    if unmatched:
        doc["evidence_appendix"] = unmatched
    n = sum(len([e for e in f.get("evidence", []) if e.get("type") == "screenshot"])
            for f in doc.get("findings", []))
    print(f"[evidence] attached {n} screenshot(s) to findings, {len(unmatched)} to appendix "
          f"(from {evdir})", file=sys.stderr)


_CLIENT = None


def _llm_client():
    """LLM client: ARTEX's own profile when ARTEX_LLM_PROFILE is set (read-only lookup,
    key never copied anywhere), else the env-configured default. Built once."""
    global _CLIENT
    if _CLIENT is None:
        from llm import default_client
        if os.getenv("ARTEX_LLM_PROFILE") and not os.getenv("LLM_API_KEY"):
            from ingest import artex
            from llm import OpenAICompatClient
            cfg = artex.llm_profile(int(os.environ["ARTEX_LLM_PROFILE"]))
            print(f"[artex] LLM: ARTEX profile #{os.environ['ARTEX_LLM_PROFILE']} ({cfg['model']})",
                  file=sys.stderr)
            _CLIENT = OpenAICompatClient(**cfg)
        else:
            _CLIENT = default_client()
    return _CLIENT


def shots_dir_for(args) -> Path:
    """Where screenshots are kept. They are evidence: never deleted by the agent
    (manager's rule, 2026-11-30) — only a person removes them."""
    if args.shots_dir:
        return Path(args.shots_dir)
    out = Path(args.output)
    return out.with_name(out.stem + "_shots")


def _capture(args, data):
    """Evidence screenshots into a persistent dir next to the report (kept after rendering)."""
    from capture import capture_findings, load_auth
    client = None
    if not args.artex_direct and args.input is None:
        try:
            client = _llm_client()
        except Exception as e:  # no LLM -> deterministic capture plans
            print(f"[capture] no LLM for planning ({type(e).__name__}); default plans", file=sys.stderr)
    out_dir = shots_dir_for(args)
    out_dir.mkdir(parents=True, exist_ok=True)
    return capture_findings(data, client, auth=load_auth(args.capture_auth), lang=args.lang,
                            out_dir=str(out_dir), log=lambda m: print(m, file=sys.stderr))


def _validate(data):
    try:
        import jsonschema
    except ImportError:
        print("[warn] jsonschema not installed; skipping validation", file=sys.stderr)
        return
    schema = json.loads((HERE / "schema" / "findings.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate({k: v for k, v in data.items() if not k.startswith("_")}, schema)


def _write_findings(args, doc):
    if args.findings_out:
        Path(args.findings_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.findings_out).write_text(json.dumps(doc, ensure_ascii=False, indent=2),
                                           encoding="utf-8")
        print(f"Findings written: {args.findings_out}")


def _load_findings(args):
    """Return the findings doc either from --input or by running ingest+synthesize for --flow-id."""
    if args.input:
        return json.loads(Path(args.input).read_text(encoding="utf-8"))

    if args.artex_task is not None or args.artex_export:
        from ingest import artex
        bundle = (artex.build_bundle(args.artex_task) if args.artex_task is not None
                  else artex.build_bundle_from_export(args.artex_export))
    elif args.from_export:
        from ingest import build_bundle_from_export
        bundle = build_bundle_from_export(args.from_export)
    elif args.bundle_in:
        bundle = json.loads(Path(args.bundle_in).read_text(encoding="utf-8"))
    else:
        from ingest import build_bundle
        bundle = build_bundle(args.flow_id)

    if args.bundle_out:
        Path(args.bundle_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.bundle_out).write_text(json.dumps(bundle, ensure_ascii=False, indent=2, default=str),
                                         encoding="utf-8")
        print(f"Bundle written: {args.bundle_out}")

    if args.control_only:
        from assemble import control_only_doc
        doc = control_only_doc(bundle)
        _attach_evidence(bundle, doc)
        return doc

    is_artex = bundle.get("source") == "artex"
    if is_artex and args.artex_direct:
        from ingest import artex
        doc = artex.direct_doc(bundle, args.lang)
        _attach_evidence(bundle, doc)
        _write_findings(args, doc)
        return doc

    if is_artex:
        # small validated LLM calls on top of the deterministic mapping (synthesize/artex_refine.py)
        from ingest import artex
        from synthesize.artex_refine import refine
        client = _llm_client()
        doc = refine(bundle, client, lang=args.lang,
                     log=lambda m: print(m, file=sys.stderr))
        doc, added = artex.backfill(doc, bundle, args.lang)  # final safety net; normally a no-op
        if added:
            print(f"[artex] uncovered ARTEX finding(s) backfilled: {added}", file=sys.stderr)
    else:
        from synthesize import synthesize
        client = _llm_client()
        doc = synthesize(bundle, client, lang=args.lang)
        # checklist item per finding judged by the LLM; codes renumbered in checklist order
        from synthesize.classify import classify_and_apply
        doc = classify_and_apply(doc, client, args.lang, item_enrichment=False,
                                 log=lambda m: print(m, file=sys.stderr))
        # assets and control-evidence are more reliable deterministically than from the LLM
        from assemble import extract_assets
        doc["assets"] = extract_assets(bundle)
    approvals = [{"id": h.get("id"), "subtask_id": h.get("subtask_id"),
                  "text": h.get("question") or h.get("intent") or ""}
                 for h in bundle.get("hitl_events", [])]
    refusals = [{"id": r.get("id"), "text": r.get("message", "")}
                for r in bundle.get("scope_refusals", [])]
    if approvals or refusals:
        doc["control_evidence"] = {"approvals": approvals, "refusals": refusals}
    _attach_evidence(bundle, doc)
    _write_findings(args, doc)
    dropped = doc.get("_meta", {}).get("dropped_unsupported_findings") or []
    if dropped:
        print(f"[grounding] dropped {len(dropped)} unsupported finding(s): {dropped}", file=sys.stderr)
    return doc


def main(argv=None):
    ap = argparse.ArgumentParser(description="Generate a KPMG-style pentest report")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--flow-id", type=int, help="PentAGI flow id via live DB (ingest + synthesize)")
    src.add_argument("--from-export", help="directory of read-only JSON exports (ingest + synthesize)")
    src.add_argument("--bundle-in", help="a pre-built normalized bundle JSON (skip DB)")
    src.add_argument("--input", help="findings JSON (render only)")
    src.add_argument("--artex-task", type=int, help="ARTEX task id via live DB (ARTEX_PG* env, read-only)")
    src.add_argument("--artex-export", help="ARTEX task raw JSON from scripts/artex_export.sh")
    ap.add_argument("--artex-direct", action="store_true",
                    help="ARTEX only, no LLM: map ARTEX findings 1:1 onto the report schema")
    ap.add_argument("--control-only", action="store_true",
                    help="no LLM: render only the HITL control-evidence section from the bundle")
    ap.add_argument("--output", default="output/report.docx")
    ap.add_argument("--lang", choices=["ko", "en"], default="ko",
                    help="report language (default: ko; en for the English variant)")
    ap.add_argument("--bundle-out", help="also save the normalized evidence bundle")
    ap.add_argument("--findings-out", help="also save the synthesized findings JSON")
    ap.add_argument("--no-validate", action="store_true")
    ap.add_argument("--capture", action="store_true",
                    help="take evidence screenshots of in-scope pages (Playwright) and embed them")
    ap.add_argument("--capture-auth", help="JSON with the test account: login_url, username, password "
                                           "[, username_field, password_field, submit, success_url_contains]")
    ap.add_argument("--shots-dir", help="where screenshots are kept (default: <output stem>_shots/ "
                                        "next to the docx). Screenshots are evidence and are never deleted.")
    ap.add_argument("--keep-shots", help="also copy the screenshots to this dir")
    args = ap.parse_args(argv)

    data = _load_findings(args)
    shots = _capture(args, data) if args.capture else None
    if not args.no_validate:
        _validate(data)
    if shots and args.findings_out:
        _write_findings(args, data)
    from render import render_report
    out = render_report({k: v for k, v in data.items() if not k.startswith("_")}, args.output,
                        lang=args.lang)
    print(f"Report written: {out}")
    if shots:
        print(f"Screenshots kept: {shots}")
        if args.keep_shots:
            import shutil
            Path(args.keep_shots).mkdir(parents=True, exist_ok=True)
            for f in Path(shots).iterdir():
                if f.is_file():
                    shutil.copy2(f, Path(args.keep_shots) / f.name)


if __name__ == "__main__":
    main()
