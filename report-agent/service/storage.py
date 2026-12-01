"""Where finished reports and screenshots are stored.

Two back ends with the same interface:
  LocalStore — files stay where the job wrote them (default; no S3 configured yet)
  S3Store    — uploads to s3://<bucket>/<group>/task-<n>/<job>/... and hands out
               short-lived presigned download links

Nothing here ever deletes or overwrites: every job writes under its own unique
prefix, and removal is left to a person (manager's rule, 2026-11-30).

S3 is enabled by REPORT_S3_BUCKET. Credentials come from boto3's normal chain —
on EC2 that is the instance role (no access keys in env or files).
"""

import mimetypes
import os
import re
from pathlib import Path

_SAFE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


DEFAULT_KEY_TEMPLATE = "{prefix}/{group}/task-{task_id}/report/{job_id}"


def key_prefix(task_id: int, job_id: str, group: str) -> str:
    """S3 folder for one job, from REPORT_S3_KEY_TEMPLATE (placeholders: prefix, group,
    task_id, job_id). Default: <REPORT_S3_PREFIX>/<group>/task-<n>/report/<job_id> — the
    report sits in a report/ subfolder next to whatever else lives under task-<n>/."""
    if not _SAFE.match(group) or not _SAFE.match(job_id):
        raise ValueError("unsafe key component")
    tmpl = os.getenv("REPORT_S3_KEY_TEMPLATE") or DEFAULT_KEY_TEMPLATE
    key = tmpl.format(prefix=os.getenv("REPORT_S3_PREFIX", "").strip("/"), group=group,
                      task_id=int(task_id), job_id=job_id)
    parts = [p for p in key.split("/") if p]          # an empty prefix leaves no leading '/'
    if ".." in parts or not parts:
        raise ValueError("bad key template")
    return "/".join(parts)


class LocalStore:
    kind = "local"

    def __init__(self, host_root=None, container_root="/out"):
        # REPORT_HOST_OUT_DIR maps the container's /out to the host path people can find
        self.host_root = host_root or os.getenv("REPORT_HOST_OUT_DIR")
        self.container_root = container_root

    def put(self, path: Path, key: str) -> dict:
        p = Path(path)
        if self.host_root:
            try:
                rel = p.relative_to(self.container_root).as_posix()
                return {"kind": "local", "path": self.host_root.rstrip("/") + "/" + rel}
            except ValueError:
                pass
        return {"kind": "local", "path": str(p)}

    def link(self, ref: dict, filename: str = None):
        return None


class S3Store:
    kind = "s3"

    def __init__(self, bucket, region=None, client=None, expires=None):
        self.bucket = bucket
        self.expires = int(expires or os.getenv("REPORT_S3_LINK_SECONDS", "3600"))
        if client is None:
            import boto3
            client = boto3.client("s3", region_name=region or os.getenv("AWS_REGION") or None)
        self.s3 = client

    def put(self, path: Path, key: str) -> dict:
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        if str(path).endswith(".docx"):
            ctype = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        self.s3.upload_file(str(path), self.bucket, key,
                            ExtraArgs={"ContentType": ctype, "ServerSideEncryption": "AES256"})
        return {"kind": "s3", "bucket": self.bucket, "key": key}

    def link(self, ref: dict, filename: str = None):
        params = {"Bucket": ref["bucket"], "Key": ref["key"]}
        if filename:
            params["ResponseContentDisposition"] = f'attachment; filename="{filename}"'
        return self.s3.generate_presigned_url("get_object", Params=params, ExpiresIn=self.expires)


def from_env():
    bucket = os.getenv("REPORT_S3_BUCKET")
    return S3Store(bucket) if bucket else LocalStore()
