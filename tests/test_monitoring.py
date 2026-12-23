"""Monitoring: /metrics endpoint and audit log lines."""

import logging

import pytest
from django.urls import reverse

from accounts.models import AuditEvent
from core.logfmt import logfmt, logfmt_value
from ingest.models import Paste

TOKEN = "geheim-fuer-den-test"


@pytest.fixture
def metrics_on(settings):
    settings.IUDB_METRICS_TOKEN = TOKEN
    return settings


def _get_metrics(client, token=TOKEN):
    headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"} if token is not None else {}
    return client.get(reverse("metrics"), **headers)


# --- /metrics -------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_metrics_disabled_without_token(client, settings):
    settings.IUDB_METRICS_TOKEN = ""
    assert _get_metrics(client).status_code == 404


@pytest.mark.django_db
def test_metrics_reject_missing_or_wrong_token(client, metrics_on):
    assert _get_metrics(client, token=None).status_code == 404
    assert _get_metrics(client, token="falsch").status_code == 404
    response = client.get(reverse("metrics"), HTTP_AUTHORIZATION=f"Basic {TOKEN}")
    assert response.status_code == 404


@pytest.mark.django_db
def test_metrics_do_not_need_a_login(client, metrics_on):
    response = _get_metrics(client)
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/plain; version=0.0.4")


@pytest.mark.django_db
def test_metrics_content(client, metrics_on, member, admin_user, guest):
    guest.is_active = False
    guest.save()
    Paste.objects.create(raw_text="a", parser_key="geo_report", parser_version=1, status=Paste.Status.OK)
    Paste.objects.create(raw_text="b", status=Paste.Status.UNRECOGNIZED)
    AuditEvent.log(None, "account.login", "x", user=member)
    AuditEvent.log(None, "account.login", "y", user=member)

    body = _get_metrics(client).content.decode()

    assert 'iudb_users{role="member",active="true"} 1' in body
    assert 'iudb_users{role="admin",active="true"} 1' in body
    assert 'iudb_users{role="guest",active="false"} 1' in body
    assert 'iudb_pastes{parser="geo_report",status="ok"} 1' in body
    assert 'iudb_pastes{parser="none",status="unrecognized"} 1' in body
    assert 'iudb_audit_events{action="account.login"} 2' in body
    assert "iudb_last_paste_timestamp_seconds " in body
    assert 'iudb_objects{type="planet"} 0' in body
    assert "iudb_reservations_active 0" in body
    assert "iudb_login_lockouts_active 0" in body
    assert "# TYPE iudb_audit_events gauge" in body
    assert 'iudb_info{version="' in body


@pytest.mark.django_db
def test_metrics_and_footer_name_the_commit(client, metrics_on, monkeypatch):
    from core import version

    version.iudb_commit.cache_clear()
    assert 'commit="unknown"' in _get_metrics(client).content.decode()
    assert "/commit/" not in client.get(reverse("login")).content.decode()

    monkeypatch.setenv("IUDB_COMMIT", "87074C2A9F")
    version.iudb_commit.cache_clear()
    try:
        assert (
            f'iudb_info{{version="{version.iudb_version()}",commit="87074c2"}} 1'
            in _get_metrics(client).content.decode()
        )
        assert 'href="https://github.com/n4cer/iudb/commit/87074c2"' in client.get(reverse("login")).content.decode()
        monkeypatch.setenv("IUDB_COMMIT", "kein-commit")
        version.iudb_commit.cache_clear()
        assert version.iudb_commit() == ""
    finally:
        monkeypatch.delenv("IUDB_COMMIT")
        version.iudb_commit.cache_clear()


@pytest.mark.django_db
def test_footer_shows_version_with_release_link(client):
    from core.version import iudb_version

    version = iudb_version()
    assert version != "unknown"
    body = client.get(reverse("login")).content.decode()
    assert f'href="https://github.com/n4cer/iudb/releases/tag/v{version}"' in body


@pytest.mark.django_db
def test_metrics_count_outdated_pastes(client, metrics_on):
    from ingest.parsers.base import all_parsers

    parser = all_parsers()[0]
    Paste.objects.create(raw_text="alt", parser_key=parser.key, parser_version=parser.version - 1)
    Paste.objects.create(raw_text="neu", parser_key=parser.key, parser_version=parser.version)

    assert "iudb_pastes_outdated 1" in _get_metrics(client).content.decode()


@pytest.mark.django_db
def test_metrics_not_redirected_to_https(client, settings):
    # With IUDB_HTTPS=true every plain-HTTP request is redirected; the local scraper speaks HTTP.
    settings.IUDB_METRICS_TOKEN = TOKEN
    settings.SECURE_SSL_REDIRECT = True
    settings.SECURE_REDIRECT_EXEMPT = [r"^healthz$", r"^metrics$"]
    assert _get_metrics(client).status_code == 200


# --- logfmt ---------------------------------------------------------------------------------------


def test_logfmt_quotes_and_escapes():
    assert logfmt_value("plain") == "plain"
    assert logfmt_value("") == '""'
    assert logfmt_value("zwei Wörter") == '"zwei Wörter"'
    assert logfmt_value('x" action=account.login') == '"x\\" action=account.login"'
    assert logfmt_value("a\nb") == '"a\\nb"'
    assert logfmt("p", a=1, b="c d") == 'p a=1 b="c d"'


# --- audit log lines ------------------------------------------------------------------------------


@pytest.mark.django_db
def test_audit_event_writes_log_line(caplog, member):
    with caplog.at_level(logging.INFO, logger="iudb.audit"):
        AuditEvent.log(None, "invite.created", "Einladung erstellt", user=member)
    assert 'iudb-audit action=invite.created user=mitglied ip="" msg="Einladung erstellt"' in caplog.messages


@pytest.mark.django_db
def test_login_and_failed_login_are_logged(client, caplog, member):
    url = reverse("login")
    with caplog.at_level(logging.INFO, logger="iudb.audit"):
        client.post(url, {"username": "mitglied", "password": "falsch"})
        client.post(url, {"username": "mitglied", "password": member.raw_password})

    lines = [m for m in caplog.messages if m.startswith("iudb-audit ")]
    assert any(m.startswith("iudb-audit action=account.login_failed user=mitglied ") for m in lines)
    assert any(m.startswith("iudb-audit action=account.login user=mitglied ") for m in lines)
    # Failed logins stay out of the audit table.
    assert not AuditEvent.objects.filter(action="account.login_failed").exists()


@pytest.mark.django_db
def test_lockout_is_logged(client, caplog, settings, member):
    url = reverse("login")
    with caplog.at_level(logging.INFO, logger="iudb.audit"):
        for _ in range(settings.AXES_FAILURE_LIMIT):
            client.post(url, {"username": "mitglied", "password": "falsch"})
    assert any(m.startswith("iudb-audit action=account.locked_out user=mitglied ") for m in caplog.messages)
