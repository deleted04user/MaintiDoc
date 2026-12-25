"""Optional PostgreSQL registry and private MinIO snapshots."""
import hashlib
import os
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from urllib3 import PoolManager, Retry, Timeout


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


class Publications:
    def __init__(self):
        import psycopg
        from minio import Minio
        from minio.error import MinioException

        self.connect = psycopg.connect
        self.errors = (psycopg.Error, MinioException, OSError)
        self.postgres = {
            "host": os.environ["MAINTIDOC_PG_HOST"],
            "user": os.getenv("MAINTIDOC_PG_USER", "maintidoc"),
            "dbname": os.getenv("MAINTIDOC_PG_DB", "maintidoc"),
            "password": self.secret("MAINTIDOC_PG_PASSWORD_FILE"),
            "connect_timeout": 5,
        }
        self.objects = Minio(
            os.environ["MAINTIDOC_OBJECT_ENDPOINT"],
            access_key=self.secret("MAINTIDOC_OBJECT_ACCESS_FILE"),
            secret_key=self.secret("MAINTIDOC_OBJECT_SECRET_FILE"),
            secure=os.getenv("MAINTIDOC_OBJECT_TLS", "1") != "0",
            http_client=PoolManager(timeout=Timeout(connect=4, read=12), retries=Retry(total=1)),
        )
        self.bucket = os.getenv("MAINTIDOC_OBJECT_BUCKET", "maintidoc-publications")
        with self.db() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS maintidoc_publication (
                         singleton boolean PRIMARY KEY CHECK (singleton), registry jsonb NOT NULL)""")

    @staticmethod
    def secret(variable):
        secret = Path(os.environ[variable]).read_text(encoding="utf-8").strip()
        if not secret:
            raise ValueError("Secret de stockage manquant.")
        return secret

    @classmethod
    def configured(cls):
        postgres = bool(os.getenv("MAINTIDOC_PG_HOST"))
        objects = bool(os.getenv("MAINTIDOC_OBJECT_ENDPOINT"))
        if postgres != objects:
            raise ValueError("Configurez PostgreSQL et le stockage objet ensemble.")
        return cls() if postgres else None

    @contextmanager
    def db(self):
        try:
            with self.connect(**self.postgres, options="-c statement_timeout=5000") as conn:
                yield conn
        except self.errors as error:
            raise RuntimeError("Registre PostgreSQL indisponible.") from error

    @contextmanager
    def writer(self):
        # The connection owns the lock until the index update has completed.
        with self.db() as conn:
            if not conn.execute("SELECT pg_try_advisory_lock(174938050)").fetchone()[0]:
                raise RuntimeError("Une publication documentaire est déjà en cours.")
            yield

    def documents(self):
        with self.db() as conn:
            row = conn.execute("SELECT registry FROM maintidoc_publication WHERE singleton").fetchone()
            return row[0] if row else {}

    def publish(self, registry):
        from psycopg.types.json import Jsonb

        with self.db() as conn:
            conn.execute("""INSERT INTO maintidoc_publication(singleton, registry) VALUES (TRUE, %s)
                         ON CONFLICT (singleton) DO UPDATE SET registry = EXCLUDED.registry""",
                         (Jsonb(registry),))

    def upload(self, assets):
        try:
            if not self.objects.bucket_exists(self.bucket):
                self.objects.make_bucket(self.bucket)
            checksums = {}
            for path in sorted(assets.iterdir()):
                self.objects.fput_object(self.bucket, f"{assets.name}/{path.name}", str(path))
                checksums[path.name] = digest(path)
            return checksums
        except self.errors as error:
            raise RuntimeError("Publication des fichiers indisponible.") from error

    def materialize(self, path, expected):
        if not expected:
            raise PermissionError("Fichier absent de la publication.")
        if path.is_file() and digest(path) == expected:
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        incoming = path.with_name(f".{uuid4().hex}.partial")
        try:
            self.objects.fget_object(self.bucket, f"{path.parent.name}/{path.name}", str(incoming))
            if digest(incoming) != expected:
                raise ValueError("Empreinte du fichier publié invalide.")
            incoming.replace(path)
        except self.errors as error:
            raise OSError("Fichier publié indisponible.") from error
        finally:
            incoming.unlink(missing_ok=True)
        return path
