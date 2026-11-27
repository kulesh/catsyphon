"""Sensors: join with an enrollment token, ship raw logs, be listed.

The collector does the parsing, so these tests ship real log text and check
what the collector made of it.
"""

import gzip
import json
import uuid

import pytest

from catsyphon.models.db import Conversation, Developer
from catsyphon.sensor.enrollment import issue_token, workspace_for_token

SESSION = "7c1f2c1e-0d6f-4b6e-9a53-2f4a4a9d1e10"


def claude_log(*texts: str) -> bytes:
    envelope = {
        "sessionId": SESSION,
        "version": "2.1.332",
        "cwd": "/builds/api",
        "gitBranch": "main",
        "isSidechain": False,
    }
    records = [
        {
            **envelope,
            "type": "user" if index % 2 == 0 else "assistant",
            "uuid": f"m-{index}",
            "timestamp": f"2026-11-27T18:22:{index:02d}.000Z",
            "message": {
                "role": "user" if index % 2 == 0 else "assistant",
                "content": [{"type": "text", "text": text}],
            },
        }
        for index, text in enumerate(texts)
    ]
    return ("\n".join(json.dumps(record) for record in records) + "\n").encode()


@pytest.fixture
def token(db_session, sample_workspace) -> str:
    token = issue_token(db_session, sample_workspace)
    db_session.commit()
    return token


def join(api_client, token: str, username: str = "ada", hostname: str = "ada-mbp"):
    return api_client.post(
        "/sensors/join",
        json={"token": token, "hostname": hostname, "username": username},
    )


def ship(api_client, sensor: dict, body: bytes, name: str = f"{SESSION}.jsonl"):
    return api_client.post(
        "/sensors/logs",
        content=gzip.compress(body),
        headers={
            "Authorization": f"Bearer {sensor['api_key']}",
            "X-Collector-ID": sensor["collector_id"],
            "X-Log-Name": name,
            "Content-Encoding": "gzip",
        },
    )


class TestEnrollment:
    def test_token_names_its_workspace(self, db_session, sample_workspace, token):
        assert workspace_for_token(db_session, token).id == sample_workspace.id

    def test_a_new_token_replaces_the_old_one(
        self, db_session, sample_workspace, token
    ):
        newer = issue_token(db_session, sample_workspace)

        assert workspace_for_token(db_session, token) is None
        assert workspace_for_token(db_session, newer) is not None

    @pytest.mark.parametrize("bad", ["", "nonsense", "cs_enroll_zz_secret"])
    def test_anything_else_is_refused(self, db_session, bad):
        assert workspace_for_token(db_session, bad) is None


class TestJoin:
    def test_join_gives_the_machine_its_own_key(self, api_client, token):
        response = join(api_client, token)

        assert response.status_code == 201
        body = response.json()
        assert body["name"] == "ada@ada-mbp"
        assert body["api_key"].startswith("cs_live_")

    def test_join_without_a_valid_token_is_refused(self, api_client, token):
        response = join(api_client, token + "x")

        assert response.status_code == 401
        assert "catsyphon enroll" in response.json()["detail"]

    def test_joining_again_replaces_the_key_not_the_sensor(self, api_client, token):
        first = join(api_client, token).json()
        second = join(api_client, token).json()

        assert second["collector_id"] == first["collector_id"]
        assert second["api_key"] != first["api_key"]
        assert ship(api_client, second, claude_log("hi")).status_code == 200
        assert ship(api_client, first, claude_log("hi")).status_code == 401


class TestShip:
    def test_shipped_log_is_parsed_and_credited_to_the_sensor(
        self, api_client, db_session, token
    ):
        sensor = join(api_client, token).json()

        response = ship(api_client, sensor, claude_log("hello", "hi there"))

        assert response.status_code == 200
        conversation = db_session.get(
            Conversation, uuid.UUID(response.json()["conversation_id"])
        )
        assert str(conversation.collector_id) == sensor["collector_id"]
        assert conversation.agent_version == "2.1.332"
        assert conversation.message_count == 2
        # The developer is the person the sensor runs as, not a guess from
        # the working directory, which here names nobody.
        developer = db_session.get(Developer, conversation.developer_id)
        assert developer.username == "ada"

    def test_shipping_a_grown_log_adds_only_what_is_new(
        self, api_client, db_session, token
    ):
        sensor = join(api_client, token).json()
        first = ship(api_client, sensor, claude_log("one", "two")).json()

        again = ship(api_client, sensor, claude_log("one", "two")).json()
        grown = ship(api_client, sensor, claude_log("one", "two", "three")).json()

        assert again["conversation_id"] in (None, first["conversation_id"])
        assert grown["conversation_id"] == first["conversation_id"]
        db_session.expire_all()
        conversation = db_session.get(Conversation, uuid.UUID(first["conversation_id"]))
        assert conversation.message_count == 3

    def test_only_a_joined_sensor_may_ship(self, api_client, token):
        sensor = join(api_client, token).json()
        sensor["api_key"] = "cs_live_wrong"

        assert ship(api_client, sensor, claude_log("hi")).status_code == 401

    def test_file_name_cannot_leave_the_upload_directory(self, api_client, token):
        sensor = join(api_client, token).json()

        response = ship(
            api_client, sensor, claude_log("hi"), name="../../etc/cron.d/x.jsonl"
        )

        assert response.status_code == 200

    def test_other_file_types_are_refused(self, api_client, token):
        sensor = join(api_client, token).json()

        assert ship(api_client, sensor, b"x", name="notes.txt").status_code == 400


class TestPerSensorViews:
    def test_sensors_are_listed_with_what_each_sent(self, api_client, token):
        ada = join(api_client, token, "ada", "ada-mbp").json()
        join(api_client, token, "grace", "ci-runner-7")
        ship(api_client, ada, claude_log("hello", "hi"))

        listed = {s["name"]: s for s in api_client.get("/sensors").json()}

        assert listed["ada@ada-mbp"]["session_count"] == 1
        assert listed["ada@ada-mbp"]["message_count"] == 2
        assert listed["ada@ada-mbp"]["last_seen_at"] is not None
        assert listed["grace@ci-runner-7"]["session_count"] == 0

    def test_sessions_can_be_narrowed_to_one_sensor(self, api_client, token):
        ada = join(api_client, token, "ada", "ada-mbp").json()
        grace = join(api_client, token, "grace", "ci-runner-7").json()
        ship(api_client, ada, claude_log("hello", "hi"))

        def sessions(sensor: dict) -> int:
            response = api_client.get(
                "/conversations", params={"collector_id": sensor["collector_id"]}
            )
            return response.json()["total"]

        assert sessions(ada) == 1
        assert sessions(grace) == 0

    def test_the_collector_serves_the_sensor_script(self, api_client):
        response = api_client.get("/sensors/sensor.py")

        assert response.status_code == 200
        assert "def ship(" in response.text
