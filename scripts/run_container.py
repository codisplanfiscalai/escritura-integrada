"""Entrada do container. A interface é servida pela mesma API usada no desktop."""
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.reverse_proxy import forwarded_allow_ips
import uvicorn


def main():
    trusted_proxies = forwarded_allow_ips()
    if os.environ.get("ESCRITURA_DATABASE_BACKEND", "postgresql") == "postgresql":
        os.environ["ESCRITURA_DATABASE_BACKEND"] = "postgresql"
        from app.postgres_transfer import prepare_container
        from app.postgres_operational import settings_from_env
        settings = settings_from_env()
        data = Path(os.environ.get("ESCRITURA_DATA_DIR", "/data"))
        prepare_container(settings, data)
        if os.environ.get("ESCRITURA_MINIO_ENDPOINT"):
            from app.object_store import MinioFiles, prepare_startup
            from app.postgres_operational import OperationalDatabase
            create = os.environ.get("ESCRITURA_MINIO_CREATE_BUCKET", "1")
            if create not in ("0", "1"):
                raise ValueError("ESCRITURA_MINIO_CREATE_BUCKET deve ser 0 ou 1.")
            store = MinioFiles()
            report = prepare_startup(OperationalDatabase(settings, data), store, create=create == "1")
            if report is not None:
                print(f"MinIO: {report['verified_objects']} objetos verificados, {report['bytes']} bytes.", flush=True)
    from app.api import app as application
    uvicorn.run(application, host="0.0.0.0", port=8000, workers=1,
                access_log=False, proxy_headers=True, forwarded_allow_ips=trusted_proxies, ws_max_size=2048, ws_max_queue=4, ws_per_message_deflate=False, timeout_graceful_shutdown=20)


if __name__ == "__main__":
    main()
