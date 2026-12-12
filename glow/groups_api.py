"""Crews (BE-10, US-08): the endpoints. The rules are in glow/groups.py.

    POST   /api/groups                  {"name", "festival"}  -> 201 Group; 400 bad_name; 400 unknown_festival
    GET    /api/groups                                        -> 200 {"groups": [Group]}: mine, the last joined first
    GET    /api/groups/{id}                                   -> 200 Group; 404 not_found (not a member)
    GET    /api/groups/invite/{code}                          -> 200 {"name", "festival", "member_count", "is_member"};
                                                                 404 bad_invite
    POST   /api/groups/join             {"invite_code"}       -> 200 Group; 404 bad_invite;
                                                                 409 already_member (+ group_id); 409 group_full
    DELETE /api/groups/{id}/members/me                        -> 204; 404 not_found

    Group = {"id", "name", "festival", "owner_id", "invite_code": "K7Q2-9MZD", "invite_url": "/#/join/K7Q29MZD",
             "members": [{"user_id", "display_name", "is_owner", "joined_at"}], "member_limit": 8, "created_at"}

Every endpoint needs a session (401 not_signed_in), the invite preview too: it says whether the caller is already in
the crew, and a signed-out fan signs in first, then comes back to the invite (FE-08). Bodies are JSON
(glow/auth_api.py json_object).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Response

from glow import auth_api, groups

router = APIRouter()


@router.post("/api/groups", status_code=201)
def create_group(user: dict = Depends(auth_api.current_user), body: dict = Depends(auth_api.json_object)) -> dict:
    """A new crew with the caller as owner. Its Group carries the invite code and link to share."""
    return groups.create(user["id"], body.get("name"), body.get("festival"))


@router.get("/api/groups")
def my_groups(user: dict = Depends(auth_api.current_user)) -> dict:
    """The caller's crews ("Crew-urile mele")."""
    return {"groups": groups.mine(user["id"])}


@router.get("/api/groups/invite/{code}")
def invite_preview(code: str, user: dict = Depends(auth_api.current_user)) -> dict:
    """What an invite link or a typed code shows before joining."""
    return groups.preview(code, user["id"])


@router.post("/api/groups/join")
def join_group(user: dict = Depends(auth_api.current_user), body: dict = Depends(auth_api.json_object)) -> dict:
    """Join the crew of an invite code."""
    return groups.join(body.get("invite_code"), user["id"])


@router.get("/api/groups/{group_id}")
def get_group(group_id: str, user: dict = Depends(auth_api.current_user)) -> dict:
    """One of the caller's crews."""
    return groups.get(group_id, user["id"])


@router.delete("/api/groups/{group_id}/members/me", status_code=204)
def leave_group(group_id: str, user: dict = Depends(auth_api.current_user)) -> Response:
    """The caller leaves the crew (it passes to the longest-standing member, or is deleted if they were the last)."""
    groups.leave(group_id, user["id"])
    return Response(status_code=204)
