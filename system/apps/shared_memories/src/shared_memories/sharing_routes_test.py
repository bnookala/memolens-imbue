"""The routes behind the sharing rules, through the app as the workspace's proxies reach it: choosing roles, leaving a
memory, leaving Memolens, and the refusals each answers with.

A person over a share arrives with an ``X-Imbue-Identity`` header; a request with none, from this machine, is the
owner's. The app's data is the test run's scratch store (``conftest.py``).
"""

import json
from typing import Any
from uuid import uuid4

from app_schema.testing import assert_request_guard_refuses_unknown_provenance
from flask.testing import FlaskClient

from shared_memories.runner import app


def as_visitor(user_id: str) -> dict[str, str]:
    return {"X-Imbue-Identity": json.dumps({"owner": False, "user_id": user_id, "email": f"{user_id}@example.com"})}


def arrive(client: FlaskClient) -> tuple[str, dict[str, str]]:
    """A friend opens the app for the first time; answers their id and the headers their requests carry."""
    headers = as_visitor("u-" + uuid4().hex)
    answer = client.get("/api/state", headers=headers)
    assert answer.status_code == 200, answer.data
    return answer.get_json()["me"], headers


def memory_of(state: dict[str, Any], memory_id: str) -> dict[str, Any] | None:
    return next((m for m in state["memories"] if m["id"] == memory_id), None)


def gathering(client: FlaskClient) -> tuple[str, dict[str, tuple[str, dict[str, str]]]]:
    """A memory a friend started, with two friends tagged in it."""
    people = {name: arrive(client) for name in ("creator", "first", "second")}
    made = client.post("/api/memories", json={"title": "Picnic " + uuid4().hex}, headers=people["creator"][1])
    assert made.status_code == 200, made.data
    memory_id = made.get_json()["made"]
    for name in ("first", "second"):
        tagged = client.post(f"/api/memories/{memory_id}/people", json={"person_id": people[name][0]},
                             headers=people["creator"][1])  # fmt: skip
        assert tagged.status_code == 200, tagged.data
    return memory_id, people


def test_the_creator_chooses_a_role_and_everyone_in_the_memory_sees_it() -> None:
    client = app.test_client()
    memory_id, people = gathering(client)

    answer = client.post(f"/api/memories/{memory_id}/roles", json={"person_id": people["first"][0], "role": "moderator"},
                         headers=people["creator"][1])  # fmt: skip

    assert answer.status_code == 200, answer.data
    seen = memory_of(client.get("/api/state", headers=people["second"][1]).get_json(), memory_id)
    assert seen is not None
    assert {t["person"]: t["role"] for t in seen["people"]}[people["first"][0]] == "moderator"
    assert seen["keeper"] == people["creator"][0]


def test_a_contributor_is_refused_choosing_roles_and_a_bad_role_or_an_outsider_is_turned_away() -> None:
    client = app.test_client()
    memory_id, people = gathering(client)
    outsider, _ = arrive(client)

    refused = client.post(f"/api/memories/{memory_id}/roles", json={"person_id": people["second"][0], "role": "moderator"},
                          headers=people["first"][1])  # fmt: skip
    bad_role = client.post(f"/api/memories/{memory_id}/roles", json={"person_id": people["first"][0], "role": "boss"},
                           headers=people["creator"][1])  # fmt: skip
    not_in_it = client.post(f"/api/memories/{memory_id}/roles", json={"person_id": outsider, "role": "moderator"},
                            headers=people["creator"][1])  # fmt: skip

    assert refused.status_code == 403
    assert refused.get_json() == {"detail": "Only the memory's creator or a co-creator can choose co-creators and moderators."}
    assert bad_role.status_code == 400
    assert not_in_it.status_code == 404
    seen = memory_of(client.get("/api/state", headers=people["creator"][1]).get_json(), memory_id)
    assert seen is not None
    assert {t["role"] for t in seen["people"]} == {"contributor"}


def test_leaving_a_memory_and_taking_what_you_added_answers_your_state_without_it() -> None:
    client = app.test_client()
    memory_id, people = gathering(client)
    added = client.post(f"/api/memories/{memory_id}/voices", json={"text": "I brought the cake"}, headers=people["first"][1])
    assert added.status_code == 200, added.data

    answer = client.post(f"/api/memories/{memory_id}/leave", json={"is_taking_contributions": True},
                         headers=people["first"][1])  # fmt: skip

    assert answer.status_code == 200, answer.data
    assert memory_of(answer.get_json(), memory_id) is None
    seen = memory_of(client.get("/api/state", headers=people["creator"][1]).get_json(), memory_id)
    assert seen is not None
    assert seen["voices"] == []
    assert people["first"][0] not in {t["person"] for t in seen["people"]}


def test_leaving_a_memory_keeps_what_you_added_unless_you_say_otherwise() -> None:
    client = app.test_client()
    memory_id, people = gathering(client)
    client.post(f"/api/memories/{memory_id}/voices", json={"text": "Lovely day"}, headers=people["first"][1])

    answer = client.post(f"/api/memories/{memory_id}/leave", json={}, headers=people["first"][1])

    assert answer.status_code == 200, answer.data
    seen = memory_of(client.get("/api/state", headers=people["creator"][1]).get_json(), memory_id)
    assert seen is not None
    assert [(v["text"], v["by"]) for v in seen["voices"]] == [("Lovely day", people["first"][0])]


def test_the_creator_is_refused_leaving_their_memory() -> None:
    client = app.test_client()
    memory_id, people = gathering(client)

    answer = client.post(f"/api/memories/{memory_id}/leave", json={"is_taking_contributions": False},
                         headers=people["creator"][1])  # fmt: skip

    assert answer.status_code == 403
    assert "leaving Memolens hands it on" in answer.get_json()["detail"]
    assert memory_of(client.get("/api/state", headers=people["creator"][1]).get_json(), memory_id) is not None


def test_leaving_memolens_hands_the_memory_on_and_the_leaver_shows_as_left_until_they_change_something() -> None:
    client = app.test_client()
    memory_id, people = gathering(client)
    client.post(f"/api/memories/{memory_id}/voices", json={"text": "See you all"}, headers=people["creator"][1])

    answer = client.post("/api/me/leave", json={"is_taking_contributions": False}, headers=people["creator"][1])

    assert answer.status_code == 200, answer.data
    assert answer.get_json()["memories"] == []

    def leaver_as_seen() -> dict[str, Any]:
        state = client.get("/api/state", headers=people["second"][1]).get_json()
        memory = memory_of(state, memory_id)
        assert memory is not None and memory["keeper"] == people["first"][0]
        return {p["id"]: p for p in state["people"]}[people["creator"][0]]

    assert leaver_as_seen()["has_left"]
    # Their page, still open, keeps asking what it shows; that is not coming back.
    assert client.get("/api/state", headers=people["creator"][1]).status_code == 200
    assert leaver_as_seen()["has_left"]
    renamed = client.patch("/api/me", json={"name": "Back again"}, headers=people["creator"][1])
    assert renamed.status_code == 200, renamed.data
    assert not leaver_as_seen()["has_left"]


def test_the_owner_and_a_visiting_agent_cannot_leave_memolens() -> None:
    client = app.test_client()
    agent = {"X-Imbue-Identity": json.dumps({"owner": False, "agent_id": "ag-" + uuid4().hex, "agent_name": "Helper",
                                             "granter": "owner"})}  # fmt: skip

    by_owner = client.post("/api/me/leave", json={"is_taking_contributions": True})
    by_agent = client.post("/api/me/leave", json={"is_taking_contributions": True}, headers=agent)
    unreadable = client.post("/api/me/leave", json={}, headers={"X-Imbue-Identity": "not json"})

    assert by_owner.status_code == 403
    assert by_owner.get_json() == {"detail": "Memolens runs in your workspace, so you can't leave it."}
    assert by_agent.status_code == 403
    assert unreadable.status_code == 400


def test_the_request_guard_stands_ahead_of_the_app() -> None:
    assert_request_guard_refuses_unknown_provenance(app.test_client(), "GET", "/api/state")
