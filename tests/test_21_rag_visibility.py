"""21 parçası: RAG kaynak public/private görünürlüğü ve seçerek yönetim."""

import uuid

from config.loader import get_config_loader
from services import rag


def _cleanup(cfg, source, user_id=None):
    conn = cfg.connect_db()
    try:
        rag.delete_source(conn, source, user_id)
        conn.commit()
    finally:
        conn.close()


def test_private_source_not_searched_by_other_user(client, patient_headers, patient, cfg, monkeypatch):
    other_email = "qa_" + uuid.uuid4().hex[:10] + "@example.com"
    other = client.post("/api/auth/register", json={
        "email": other_email, "password": "Patient123!", "full_name": "Diger Hasta",
    })
    other_headers = {"Authorization": "Bearer " + other.json()["token"]}
    other_id = other.json()["user"]["user_id"]
    source = "qa:private:" + uuid.uuid4().hex[:8]
    try:
        client.post("/api/rag/ingest", headers=patient_headers, json={
            "source": source, "text": "Özel hasta bilgisi " + source,
        })
        conn = cfg.connect_db()
        try:
            assert rag.search(conn, other_id, source, include_public=True) == [] or all(
                item["source"] != source for item in rag.search(conn, other_id, source, include_public=True)
            )
        finally:
            conn.close()
    finally:
        _cleanup(get_config_loader(), source, patient["user_id"])
        conn = cfg.connect_db()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM users WHERE user_id=%s", (other_id,))
            conn.commit()
        finally:
            conn.close()


def test_public_toggle_makes_source_searchable(client, patient_headers, patient, cfg):
    other_email = "qa_" + uuid.uuid4().hex[:10] + "@example.com"
    other = client.post("/api/auth/register", json={
        "email": other_email, "password": "Patient123!", "full_name": "Diger Hasta",
    })
    other_headers = {"Authorization": "Bearer " + other.json()["token"]}
    other_id = other.json()["user"]["user_id"]
    source = "qa:public:" + uuid.uuid4().hex[:8]
    try:
        client.post("/api/rag/ingest", headers=patient_headers, json={
            "source": source, "text": "Paylaşılabilir kaynak " + source,
        })
        listed = client.get("/api/rag/documents", headers=patient_headers).json()["data"]
        assert any(item["source"] == source and item["owned"] for item in listed)

        toggled = client.patch(f"/api/rag/documents/{source}", headers=patient_headers,
                               json={"is_public": True})
        assert toggled.status_code == 200, toggled.text
        conn = cfg.connect_db()
        try:
            assert any(item["source"] == source for item in rag.search(conn, other_id, source))
        finally:
            conn.close()

        blocked = client.patch(f"/api/rag/documents/{source}", headers=other_headers,
                               json={"is_public": False})
        assert blocked.status_code == 404
    finally:
        _cleanup(get_config_loader(), source, patient["user_id"])
        conn = cfg.connect_db()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM users WHERE user_id=%s", (other_id,))
            conn.commit()
        finally:
            conn.close()


def test_admin_can_toggle_any_source_public(client, admin_headers, cfg):
    source = "qa:admin-public:" + uuid.uuid4().hex[:8]
    try:
        client.post("/admin/api/rag/ingest", headers=admin_headers, json={
            "source": source, "text": "Admin public kaynak " + source,
        })
        toggled = client.patch(f"/admin/api/rag/documents/{source}", headers=admin_headers,
                               json={"is_public": False})
        assert toggled.status_code == 200, toggled.text
    finally:
        _cleanup(get_config_loader(), source, None)


def test_rag_source_list_and_delete(client, patient_headers, patient):
    source = "qa:list:" + uuid.uuid4().hex[:8]
    try:
        client.post("/api/rag/ingest", headers=patient_headers, json={
            "source": source, "text": "Liste testi " + source,
        })
        listed = client.get("/api/rag/documents", headers=patient_headers).json()["data"]
        assert any(item["source"] == source and item["owned"] for item in listed)
        deleted = client.delete(f"/api/rag/documents/{source}", headers=patient_headers)
        assert deleted.status_code == 200, deleted.text
        listed = client.get("/api/rag/documents", headers=patient_headers).json()["data"]
        assert all(item["source"] != source for item in listed)
    finally:
        _cleanup(get_config_loader(), source, patient["user_id"])


def test_prospectus_source_is_always_shared(client, patient_headers, admin_headers, patient):
    """İlaç prospektüsleri sahibi kim olursa olsun public kalır."""
    other_email = "qa_" + uuid.uuid4().hex[:10] + "@example.com"
    other = client.post("/api/auth/register", json={
        "email": other_email, "password": "Patient123!", "full_name": "Diger Hasta",
    })
    other_id = other.json()["user"]["user_id"]
    source = "prospektus:qa-" + uuid.uuid4().hex[:8]
    try:
        created = client.post("/api/rag/ingest", headers=patient_headers, json={
            "source": source, "text": "Prospektüs metni " + source,
        })
        assert created.status_code == 200, created.text

        # Sahibi özelleştiremez; admin de public'ten çıkaramaz.
        blocked = client.patch(f"/api/rag/documents/{source}", headers=patient_headers,
                               json={"is_public": False})
        assert blocked.status_code == 400, blocked.text
        blocked = client.patch(f"/admin/api/rag/documents/{source}", headers=admin_headers,
                               json={"is_public": False})
        assert blocked.status_code == 400, blocked.text

        # Başka kullanıcının listesinde ve aramasında görünür.
        conn = get_config_loader().connect_db()
        try:
            assert any(item["source"] == source for item in rag.search(conn, other_id, source))
        finally:
            conn.close()
    finally:
        _cleanup(get_config_loader(), source, patient["user_id"])
        conn = get_config_loader().connect_db()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM users WHERE user_id=%s", (other_id,))
            conn.commit()
        finally:
            conn.close()