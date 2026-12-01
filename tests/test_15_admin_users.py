"""15 parçası: admin kullanıcı oluşturma ve aktiflik yönetimi."""

import shutil
import uuid
from pathlib import Path

import psycopg2

from config.loader import get_config_loader


def _email(prefix):
    return prefix + "_" + uuid.uuid4().hex[:8] + "@example.com"


def _cleanup(user_ids):
    cfg = get_config_loader()
    conn = psycopg2.connect(
        host=cfg.get("db_host"),
        port=int(cfg.get("db_port", "5432")),
        dbname=cfg.get("db_name"),
        user=cfg.get("db_user"),
        password=cfg.get("db_password", ""),
    )
    try:
        with conn.cursor() as cur:
            for user_id in user_ids:
                cur.execute("DELETE FROM users WHERE user_id = %s", (user_id,))
        conn.commit()
    finally:
        conn.close()


def test_admin_creates_patient_and_patient_can_login(client, admin_headers):
    email = _email("qa_admin_patient")
    created = client.post("/admin/api/users", json={
        "email": email,
        "password": "AdminCreated123!",
        "full_name": "Admin Yarattigi Hasta",
        "role": "patient",
        "city": "Ankara",
        "height_cm": 170,
        "weight_kg": 65,
        "birth_year": 1991,
    }, headers=admin_headers)
    assert created.status_code == 201, created.text
    body = created.json()
    user = body["data"]
    assert user["role"] == "patient"
    assert user["is_active"] is True
    assert "password" not in user and "password_hash" not in user
    assert "password_hash" not in body

    login = client.post("/api/auth/login", json={
        "email": email, "password": "AdminCreated123!"
    })
    assert login.status_code == 200, login.text
    assert login.json()["user"]["user_id"] == user["user_id"]

    _cleanup([user["user_id"]])


def test_admin_creates_admin_and_login(client, admin_headers):
    email = _email("qa_admin_admin")
    created = client.post("/admin/api/users", json={
        "email": email,
        "password": "AdminCreated123!",
        "full_name": "Ikinci Admin",
        "role": "admin",
    }, headers=admin_headers)
    assert created.status_code == 201, created.text
    user = created.json()["data"]
    assert user["role"] == "admin"

    login = client.post("/admin/api/auth/login", json={
        "email": email, "password": "AdminCreated123!"
    })
    assert login.status_code == 200, login.text

    _cleanup([user["user_id"]])


def test_admin_user_validation(client, admin_headers):
    email = _email("qa_admin_valid")
    created = client.post("/admin/api/users", json={
        "email": email, "password": "AdminCreated123!",
        "full_name": "Validasyon", "role": "patient",
    }, headers=admin_headers)
    assert created.status_code == 201, created.text
    user_id = created.json()["data"]["user_id"]

    duplicate = client.post("/admin/api/users", json={
        "email": email, "password": "OtherPassword123!",
        "full_name": "Tekrar", "role": "patient",
    }, headers=admin_headers)
    assert duplicate.status_code == 400

    bad_role = client.post("/admin/api/users", json={
        "email": _email("qa_admin_role"), "password": "AdminCreated123!",
        "full_name": "Rol", "role": "superuser",
    }, headers=admin_headers)
    assert bad_role.status_code == 400

    short_password = client.post("/admin/api/users", json={
        "email": _email("qa_admin_short"), "password": "123",
        "full_name": "Kisa", "role": "patient",
    }, headers=admin_headers)
    assert short_password.status_code == 400

    _cleanup([user_id])


def test_admin_toggle_user_active(client, admin_headers):
    email = _email("qa_admin_toggle")
    created = client.post("/admin/api/users", json={
        "email": email, "password": "AdminCreated123!",
        "full_name": "Ac Kapat", "role": "patient",
    }, headers=admin_headers)
    user_id = created.json()["data"]["user_id"]

    try:
        payload = {"email": email, "password": "AdminCreated123!"}
        assert client.post("/api/auth/login", json=payload).status_code == 200

        deactivated = client.patch(
            "/admin/api/users/" + str(user_id),
            json={"is_active": False}, headers=admin_headers,
        )
        assert deactivated.status_code == 200, deactivated.text
        assert deactivated.json()["data"]["is_active"] is False
        assert client.post("/api/auth/login", json=payload).status_code == 401

        activated = client.patch(
            "/admin/api/users/" + str(user_id),
            json={"is_active": True}, headers=admin_headers,
        )
        assert activated.status_code == 200, activated.text
        assert client.post("/api/auth/login", json=payload).status_code == 200

        bad_body = client.patch(
            "/admin/api/users/" + str(user_id),
            json={"is_active": "yes"}, headers=admin_headers,
        )
        assert bad_body.status_code == 400
    finally:
        _cleanup([user_id])


def test_admin_updates_user_credentials(client, admin_headers):
    email = _email("qa_admin_update")
    new_email = _email("qa_admin_updated")
    created = client.post("/admin/api/users", headers=admin_headers, json={
        "email": email, "password": "OldPassword123!", "full_name": "Eski Ad", "role": "patient",
    })
    assert created.status_code == 201, created.text
    user_id = created.json()["data"]["user_id"]
    try:
        updated = client.put(f"/admin/api/users/{user_id}", headers=admin_headers, json={
            "email": new_email, "full_name": "Yeni Ad", "role": "admin",
            "password": "NewPassword123!", "is_active": True,
        })
        assert updated.status_code == 200, updated.text
        assert updated.json()["data"]["email"] == new_email
        assert updated.json()["data"]["role"] == "admin"
        login = client.post("/admin/api/auth/login", json={
            "email": new_email, "password": "NewPassword123!",
        })
        assert login.status_code == 200, login.text
    finally:
        _cleanup([user_id])


def test_admin_cannot_demote_self(client, admin_headers, cfg):
    login = client.post("/admin/api/auth/login", json={
        "email": "admin@medicalai.com", "password": cfg.get("admin_default_password", "changeme123"),
    })
    assert login.status_code == 200
    own_id = login.json()["user"]["user_id"]
    response = client.put(f"/admin/api/users/{own_id}", headers=admin_headers, json={
        "role": "patient",
    })
    assert response.status_code == 400


def test_admin_cannot_deactivate_self(client, admin_headers, cfg):
    login = client.post("/admin/api/auth/login", json={
        "email": "admin@medicalai.com",
        "password": cfg.get("admin_default_password", "changeme123"),
    })
    assert login.status_code == 200
    own_id = login.json()["user"]["user_id"]
    response = client.patch(
        "/admin/api/users/" + str(own_id),
        json={"is_active": False}, headers=admin_headers,
    )
    assert response.status_code == 400, response.text


def test_admin_user_create_requires_token(client):
    payload = {
        "email": _email("qa_admin_unauth"), "password": "AdminCreated123!",
        "full_name": "Yetkisiz", "role": "patient",
    }
    assert client.post("/admin/api/users", json=payload).status_code == 401
    assert client.patch(
        "/admin/api/users/1", json={"is_active": False}
    ).status_code == 401


def _db_connect(cfg):
    return psycopg2.connect(
        host=cfg.get("db_host"),
        port=int(cfg.get("db_port", "5432")),
        dbname=cfg.get("db_name"),
        user=cfg.get("db_user"),
        password=cfg.get("db_password", ""),
    )


def test_admin_deletes_user_with_all_related_data(client, admin_headers, cfg, fake_llm):
    """Kullanıcı silinince metrik, dosya, sohbet, hatırlatma ve RAG verileri gider."""
    email = _email("qa_admin_delete")
    created = client.post("/admin/api/users", headers=admin_headers, json={
        "email": email, "password": "DeleteMe123!",
        "full_name": "Silinecek Hasta", "role": "patient",
    })
    assert created.status_code == 201, created.text
    user_id = created.json()["data"]["user_id"]

    login = client.post("/api/auth/login", json={
        "email": email, "password": "DeleteMe123!",
    })
    assert login.status_code == 200, login.text
    headers = {"Authorization": "Bearer " + login.json()["token"]}

    source = "qa_admin_delete_" + uuid.uuid4().hex[:8]
    upload_root = Path(str(cfg.get("upload_dir", "uploads") or "uploads"))
    if not upload_root.is_absolute():
        upload_root = Path(__file__).resolve().parent.parent / upload_root
    user_dir = upload_root / str(user_id)

    try:
        assert client.post("/api/user/metrics", headers=headers, json={
            "name": "weight", "value": 72.5,
        }).status_code == 201
        assert client.post("/api/reminders", headers=headers, json={
            "type": "medication", "title": "Silinecek ilaç",
            "due_date": "2030-01-01T09:00:00",
        }).status_code == 201
        uploaded = client.post("/api/uploads", headers=headers, files={
            "file": ("silinecek.txt", b"silinecek dosya", "text/plain"),
        })
        assert uploaded.status_code == 200, uploaded.text
        assert client.post("/api/rag/ingest", headers=headers, json={
            "source": source, "text": "Silinecek RAG metni " + source,
        }).status_code == 200
        assert client.post("/api/chat", headers=headers, json={
            "message": "Merhaba, bu sohbet silinecek.",
        }).status_code == 200
        assert user_dir.is_dir()

        deleted = client.delete(f"/admin/api/users/{user_id}", headers=admin_headers)
        assert deleted.status_code == 200, deleted.text
        counts = deleted.json()["data"]["deleted"]
        assert counts["uploads"] == 1
        assert counts["rag_documents"] >= 1
        assert counts["files"] == 1
        assert not user_dir.exists(), "Kullanıcı dosya dizini silinmeliydi"

        conn = _db_connect(cfg)
        try:
            with conn.cursor() as cur:
                for table in (
                    "users", "health_metrics", "user_uploads",
                    "rag_documents", "conversations", "reminders",
                    "notification_preferences",
                ):
                    cur.execute(f"SELECT COUNT(*) FROM {table} WHERE user_id = %s", (user_id,))
                    assert int(cur.fetchone()[0] or 0) == 0, table
        finally:
            conn.close()

        # Silinen kullanıcının token'ı artık geçersiz.
        assert client.get("/api/user/me", headers=headers).status_code == 401
    finally:
        _cleanup([user_id])
        shutil.rmtree(user_dir, ignore_errors=True)
        conn = _db_connect(cfg)
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM rag_documents WHERE source_type = %s", (source,))
            conn.commit()
        finally:
            conn.close()


def test_admin_cannot_delete_self(client, admin_headers, cfg):
    login = client.post("/admin/api/auth/login", json={
        "email": "admin@medicalai.com",
        "password": cfg.get("admin_default_password", "changeme123"),
    })
    assert login.status_code == 200
    own_id = login.json()["user"]["user_id"]
    response = client.delete(f"/admin/api/users/{own_id}", headers=admin_headers)
    assert response.status_code == 400, response.text
    assert "kendi hesab" in response.text.lower()


def test_admin_delete_missing_user_and_auth(client, admin_headers):
    assert client.delete("/admin/api/users/99999999", headers=admin_headers).status_code == 400
    assert client.delete("/admin/api/users/1").status_code == 401
