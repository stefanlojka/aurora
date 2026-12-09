import uuid

import pytest

from app.documents.models import DocumentStatus as S
from app.identity.models import Role
from app.identity.policy import ROLE_PERMISSIONS, Permission, Principal
from app.workflows.states import ALLOWED, REPROCESSABLE, can_transition


def principal(role: Role, groups=("finance",)) -> Principal:
    return Principal(id=uuid.uuid4(), email="x@aurora.example", display_name="X", role=role,
                     access_groups=tuple(groups), auth_method="password")


def test_every_status_has_a_transition_entry():
    assert set(ALLOWED) == set(S)


@pytest.mark.parametrize(("src", "dst"), [
    (S.QUEUED, S.OCR_RUNNING), (S.OCR_RUNNING, S.OCR_COMPLETED), (S.OCR_COMPLETED, S.INFERENCE_RUNNING),
    (S.INFERENCE_RUNNING, S.IN_REVIEW), (S.IN_REVIEW, S.APPROVED), (S.IN_REVIEW, S.REJECTED),
])
def test_happy_path_transitions_are_allowed(src, dst):
    assert can_transition(src, dst)


@pytest.mark.parametrize(("src", "dst"), [
    (S.RECEIVED, S.APPROVED), (S.QUEUED, S.IN_REVIEW), (S.APPROVED, S.REJECTED),
    (S.REJECTED, S.APPROVED), (S.OCR_RUNNING, S.APPROVED),
])
def test_shortcuts_are_forbidden(src, dst):
    assert not can_transition(src, dst)


def test_processing_states_cannot_be_reprocessed():
    assert S.OCR_RUNNING not in REPROCESSABLE and S.INFERENCE_RUNNING not in REPROCESSABLE


def test_least_privilege_role_matrix():
    reader, reviewer, integration = (principal(r) for r in (Role.READER, Role.REVIEWER, Role.INTEGRATION))
    assert reader.has(Permission.DOCUMENT_READ) and not reader.has(Permission.DOCUMENT_UPLOAD)
    assert not reader.has(Permission.DOCUMENT_REVIEW)
    assert reviewer.has(Permission.DOCUMENT_REVIEW) and not reviewer.has(Permission.MODELS_MANAGE)
    assert not reviewer.has(Permission.AUDIT_READ) and not reviewer.has(Permission.USERS_MANAGE)
    assert integration.has(Permission.RESULTS_READ)
    assert not integration.has(Permission.DOCUMENT_READ), "integration clients get approved results only"
    admin = principal(Role.ADMIN)
    assert all(admin.has(p) for p in Permission)


def test_every_role_has_a_permission_set():
    assert set(ROLE_PERMISSIONS) >= {Role.REVIEWER, Role.READER, Role.INTEGRATION}


def test_group_access():
    p = principal(Role.REVIEWER, groups=("finance",))
    assert p.can_access_group("finance") and not p.can_access_group("social-services")
    assert principal(Role.ADMIN, groups=()).can_access_group("anything")
