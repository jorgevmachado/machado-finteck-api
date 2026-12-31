from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, PropertyMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi_pagination import LimitOffsetParams
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core.pagination import CustomLimitOffsetPage
from app.domain.receipt.rules.field.schema import ReceiptFieldRuleCreateSchema
from app.domain.receipt.rules.identification.schema import (
    ReceiptIdentificationRuleCreateSchema,
)
from app.domain.receipt.rules.schema import (
    ReceiptRulesCreateSchema,
    ReceiptRulesFilter,
    ReceiptRulesUpdateSchema,
)
from app.domain.receipt.rules.service import ReceiptRulesService
from app.domain.institution.service import InstitutionService
from app.models import ReceiptFieldRule, ReceiptIdentificationRule, utcnow

pytestmark = pytest.mark.asyncio
MODULE = "app.domain.receipt.rules.service"

BANK = SimpleNamespace(id=uuid4(), name="Bank", name_code="banco_do_brasil")


@pytest.fixture
def service(rules_repository):
    instance = ReceiptRulesService(rules_repository)
    stub = SimpleNamespace(
        find_by=AsyncMock(return_value=BANK),
        resolve=AsyncMock(return_value=BANK),
        resolve_in_transaction=AsyncMock(return_value=BANK),
    )
    with patch.object(
        ReceiptRulesService,
        "institution_service",
        new_callable=PropertyMock,
        return_value=stub,
    ):
        yield instance


@pytest.fixture
def create_payload():
    return ReceiptRulesCreateSchema(name="Bank", institution_id=BANK.id)


async def test_list_all_passes_active_filter_and_preserves_live_children(
    rules_repository, user, profile
):
    inactive = ReceiptIdentificationRule(
        profile_id=profile.id, pattern="inactive", weight=100, is_active=False
    )
    deleted = ReceiptIdentificationRule(
        profile_id=profile.id, pattern="deleted", weight=100
    )
    deleted.deleted_at = utcnow()
    profile.identification_rules.extend([inactive, deleted])
    profile.field_rules.append(
        ReceiptFieldRule(
            profile_id=profile.id,
            field_name="category",
            configuration={"strategy": "not_found"},
            is_active=False,
        )
    )
    rules_repository.list_all.return_value = [profile]

    filters = ReceiptRulesFilter(is_active=True, scope="private", limit=None)
    result = await ReceiptRulesService(rules_repository).list_profiles(filters, user)

    rules_repository.list_all.assert_awaited_once_with(
        page_filter=filters,
        user_id=user.id,
    )
    assert len(result) == 1
    assert [rule.pattern for rule in result[0].identification_rules] == [
        "BANK",
        "inactive",
    ]
    assert [rule.field_name for rule in result[0].field_rules] == ["payer", "category"]


async def test_create_owns_nested_aggregate_and_logs_only_after_commit(
    service, rules_repository, user, rule_payload, create_payload
):
    payload = create_payload.model_copy(
        update={
            "field_rules": [ReceiptFieldRuleCreateSchema.model_validate(rule_payload)],
            "identification_rules": [
                ReceiptIdentificationRuleCreateSchema.model_validate(
                    {"pattern": "BANK", "weight": 2}
                )
            ],
        }
    )
    with patch("app.core.service.base.log_service_success") as success:
        success.side_effect = lambda *args, **kwargs: (
            None if rules_repository.committed else pytest.fail("Success before commit")
        )
        result = await service.create_profile(user, payload)
    entity = rules_repository.save_profile.await_args.args[0]
    assert entity.user_id == user.id
    assert entity.institution_id == BANK.id
    assert entity.institution_code == "BANCO_DO_BRASIL"
    assert result.id == entity.id and result.scope == "private"
    assert entity.field_rules[0].configuration["parser"] == "text"
    assert entity.identification_rules[0].profile_id == entity.id
    assert "patterns" not in str(success.call_args)


async def test_create_duplicate_returns_conflict_without_save(
    service, rules_repository, user, profile
):
    rules_repository.find_by_institution.return_value = profile
    with pytest.raises(HTTPException) as caught:
        await service.create_profile(
            user, ReceiptRulesCreateSchema(name="Other name", institution_id=BANK.id)
        )
    assert caught.value.status_code == 409
    rules_repository.save_profile.assert_not_awaited()
    assert rules_repository.rolled_back


async def test_create_rejects_an_institution_from_another_user(
    service, rules_repository, user
):
    service.institution_service.find_by.return_value = None
    with pytest.raises(HTTPException) as caught:
        await service.create_profile(
            user, ReceiptRulesCreateSchema(name="Bank", institution_id=uuid4())
        )
    assert caught.value.status_code == 404
    rules_repository.save_profile.assert_not_awaited()


async def test_entity_builder_validates_and_normalizes_nested_payload(
    service, rules_repository, user, rule_payload
):
    entity = service._build_entity(
        user.id,
        {
            "name": "  Bank  ",
            "institution_id": str(BANK.id),
            "field_rules": [rule_payload],
            "identification_rules": [{"pattern": "BANK", "weight": 2}],
        },
    )
    assert entity.name == "Bank"
    assert entity.institution_id == BANK.id
    assert entity.user_id == user.id
    assert entity.field_rules[0].profile_id == entity.id
    assert entity.field_rules[0].configuration["parser"] == "text"
    assert entity.identification_rules[0].profile_id == entity.id
    assert entity.identification_rules[0].pattern == "BANK"
    with pytest.raises(ValidationError):
        service._build_entity(
            user.id,
            {"name": "Bank", "institution_id": str(BANK.id), "is_active": "yes"},
        )
    rules_repository.save_profile.assert_not_awaited()


async def test_list_and_find_map_complete_aggregate_and_keep_pagination(
    rules_repository, user, profile
):
    service = ReceiptRulesService(rules_repository)
    rules_repository.list_all.return_value = [profile]
    filters = ReceiptRulesFilter()
    result = await service.list_profiles(filters, user)
    assert result[0].id == profile.id
    rules_repository.list_all.assert_awaited_with(page_filter=filters, user_id=user.id)
    rules_repository.list_all.return_value = CustomLimitOffsetPage.create(
        [profile], params=LimitOffsetParams(limit=2, offset=0), total=5
    )
    page = await service.list_profiles(filters, user)
    assert page.meta.total == 5 and page.items[0].id == profile.id
    rules_repository.find_by.return_value = profile
    assert (await service.find_profile(profile.id, user)).id == profile.id
    rules_repository.find_by.assert_awaited_with(
        filters={"id": profile.id}, user_id=user.id
    )


@pytest.mark.parametrize("operation", ["find_by", "update", "delete"])
async def test_missing_or_foreign_profiles_return_404(
    rules_repository, user, operation
):
    service = ReceiptRulesService(rules_repository)
    with pytest.raises(HTTPException) as caught:
        if operation == "update":
            await service.update_profile(uuid4(), ReceiptRulesUpdateSchema(), user)
        else:
            await getattr(
                service,
                {"find_by": "find_profile", "delete": "delete_profile"}[operation],
            )(uuid4(), user)
    assert caught.value.status_code == 404
    rules_repository.save_profile.assert_not_awaited()
    rules_repository.delete_profile.assert_not_awaited()


@pytest.mark.parametrize("operation", ["update", "delete"])
async def test_general_is_read_only(rules_repository, user, profile, operation):
    profile.user_id = None
    profile.institution_id = None
    profile.institution_code = None
    rules_repository.find_by.return_value = profile
    service = ReceiptRulesService(rules_repository)
    assert (await service.find_profile(profile.id, user)).scope == "system"
    with pytest.raises(HTTPException) as caught:
        if operation == "update":
            await service.update_profile(
                profile.id, ReceiptRulesUpdateSchema(name="Changed"), user
            )
        else:
            await service.delete_profile(profile.id, user)
    assert caught.value.status_code == 403
    rules_repository.save_profile.assert_not_awaited()
    rules_repository.delete_profile.assert_not_awaited()


async def test_update_omission_empty_and_mixed_collections(
    rules_repository, user, profile, rule_payload
):
    service = ReceiptRulesService(rules_repository)
    rules_repository.find_by.return_value = profile
    await service.update_profile(
        profile.id, ReceiptRulesUpdateSchema(name="Renamed"), user
    )
    rules_repository.find_by.assert_awaited_with(
        filters={"id": profile.id}, user_id=user.id, for_update=True
    )
    assert profile.name == "Renamed"
    assert rules_repository.save_profile.await_args.kwargs == {
        "fields": None,
        "identification": None,
    }
    first = profile.field_rules[0]
    payload = ReceiptRulesUpdateSchema(
        field_rules=[
            {"id": first.id, **rule_payload},
            {"field_name": "category", "configuration": {"strategy": "not_found"}},
        ],
        identification_rules=[],
    )
    await service.update_profile(profile.id, payload, user)
    plans = rules_repository.save_profile.await_args.kwargs
    assert plans["fields"].entries[0].id == first.id
    assert plans["fields"].entries[1].id is None
    assert plans["identification"].remove_ids == (profile.identification_rules[0].id,)


async def test_invalid_second_collection_never_changes_root_or_saves(
    rules_repository, user, profile, rule_payload
):
    rules_repository.find_by.return_value = profile
    payload = ReceiptRulesUpdateSchema(
        name="Should not change",
        field_rules=[rule_payload],
        identification_rules=[{"id": uuid4(), "pattern": "BANK", "weight": 1}],
    )
    with pytest.raises(HTTPException) as caught:
        await ReceiptRulesService(rules_repository).update_profile(
            profile.id, payload, user
        )
    assert caught.value.status_code == 422
    assert profile.name == "Banco"
    rules_repository.save_profile.assert_not_awaited()


async def test_duplicate_final_fields_rejected_before_save(
    rules_repository, user, profile, rule_payload
):
    rules_repository.find_by.return_value = profile
    with pytest.raises(HTTPException) as caught:
        await ReceiptRulesService(rules_repository).update_profile(
            profile.id,
            ReceiptRulesUpdateSchema(field_rules=[rule_payload, rule_payload]),
            user,
        )
    assert caught.value.status_code == 422
    rules_repository.save_profile.assert_not_awaited()


async def test_delete_locks_then_delegates(rules_repository, user, profile):
    rules_repository.find_by.return_value = profile
    result = await ReceiptRulesService(rules_repository).delete_profile(
        profile.id, user
    )
    rules_repository.find_by.assert_awaited_with(
        filters={"id": profile.id}, user_id=user.id, for_update=True
    )
    rules_repository.delete_profile.assert_awaited_once_with(profile)
    assert str(profile.id) in result.message and rules_repository.committed


@pytest.mark.parametrize(
    "operation", ["create", "find_by", "list_all", "update", "delete", "seed_defaults"]
)
async def test_infrastructure_errors_are_not_success_or_empty(
    service, rules_repository, user, operation
):
    failure = OperationalError("query", {}, RuntimeError("database unavailable"))
    rules_repository.find_by.side_effect = failure
    rules_repository.find_by_institution.side_effect = failure
    rules_repository.list_all.side_effect = failure
    with patch("app.core.service.base.log_service_success") as success:
        with pytest.raises(HTTPException) as caught:
            if operation == "create":
                await service.create_profile(
                    user, ReceiptRulesCreateSchema(name="Bank", institution_id=BANK.id)
                )
            elif operation == "update":
                await service.update_profile(uuid4(), ReceiptRulesUpdateSchema(), user)
            elif operation == "list_all":
                await service.list_profiles(ReceiptRulesFilter(), user)
            elif operation == "seed_defaults":
                await service.seed_defaults(user)
            else:
                await getattr(
                    service,
                    {"find_by": "find_profile", "delete": "delete_profile"}[operation],
                )(uuid4(), user)
    assert caught.value.status_code == 500 and caught.value.__cause__ is failure
    success.assert_not_called()


async def test_commit_failure_does_not_read_expired_user_metadata(
    service, rules_repository
):
    expired = False
    owner_id = uuid4()

    class ExpiringUser:
        @property
        def id(self):
            assert not expired
            return owner_id

        @property
        def username(self):
            assert not expired
            return "owner"

    @asynccontextmanager
    async def fail_commit():
        nonlocal expired
        yield
        expired = True
        raise RuntimeError("commit failed")

    rules_repository.transaction = fail_commit
    with patch("app.core.service.base.log_service_success") as success:
        with pytest.raises(HTTPException) as caught:
            await service.create_profile(
                ExpiringUser(),
                ReceiptRulesCreateSchema(name="Bank", institution_id=BANK.id),
            )
    assert caught.value.status_code == 500
    assert isinstance(caught.value.__cause__, RuntimeError)
    success.assert_not_called()


async def test_integrity_translation_only_recognizes_known_constraint(rules_repository):
    service = ReceiptRulesService(rules_repository)
    diagnostic = RuntimeError("duplicate")
    diagnostic.diag = SimpleNamespace(
        constraint_name="uq_receipt_profiles_owner_institution_live"
    )
    wrapper = RuntimeError("wrapped")
    wrapper.__cause__ = diagnostic
    error = service._translate_exception(IntegrityError("insert", {}, wrapper))
    assert isinstance(error, HTTPException) and error.status_code == 409
    unknown = IntegrityError("insert", {}, RuntimeError("unknown constraint"))
    assert service._translate_exception(unknown) is unknown


async def test_inherited_operation_translates_profile_integrity_error(
    service, rules_repository, user
):
    diagnostic = RuntimeError("duplicate")
    diagnostic.diag = SimpleNamespace(
        constraint_name="uq_receipt_profiles_owner_institution_live"
    )
    rules_repository.save_profile.side_effect = IntegrityError("insert", {}, diagnostic)
    with patch("app.core.service.base.log_service_success") as success:
        with pytest.raises(HTTPException) as caught:
            await service.create_profile(
                user, ReceiptRulesCreateSchema(name="Bank", institution_id=BANK.id)
            )
    assert caught.value.status_code == 409
    assert caught.value.detail == "Institution profile already exists"
    assert rules_repository.rolled_back
    success.assert_not_called()


async def test_inherited_operation_logs_domain_context_after_commit(
    rules_repository, user, profile
):
    rules_repository.find_by.return_value = profile
    with patch("app.core.service.base.log_service_success") as success:
        await ReceiptRulesService(rules_repository).delete_profile(profile.id, user)
    context = success.call_args.kwargs
    assert context["operation"] == "delete"
    assert context["user_request"] == user.username
    assert context["logger"].extra == {"target_id": str(profile.id)}
    assert context["logger"].logger.name == MODULE
    assert rules_repository.committed


@pytest.mark.parametrize(
    "unavailable", ["profile", "rule", "inactive_rule", "deleted_rule"]
)
async def test_source_skips_unavailable_rules(
    rules_repository, user, profile, unavailable
):
    rules_repository.find_by.return_value = profile
    if unavailable == "profile":
        profile.is_active = False
    elif unavailable != "rule":
        rule = profile.field_rules[0]
        rule.field_name = "source_institution"
        if unavailable == "inactive_rule":
            rule.is_active = False
        else:
            rule.deleted_at = profile.created_at
    with patch(f"{MODULE}.extract_source", AsyncMock()) as engine:
        result = await ReceiptRulesService(rules_repository).extract_source_institution(
            profile.id, "text", user, identified=False
        )
    assert result.status == "not_found"
    engine.assert_not_awaited()


async def test_invalid_persisted_rule_and_engine_failures_are_explicit(
    rules_repository, user, profile
):
    rule = profile.field_rules[0]
    rule.field_name = "source_institution"
    rule.configuration = {"strategy": "constant", "value": "Bank"}
    rules_repository.find_by.return_value = profile
    service = ReceiptRulesService(rules_repository)
    with patch(
        f"{MODULE}.extract_source", AsyncMock(side_effect=RuntimeError("timeout"))
    ):
        with pytest.raises(HTTPException) as caught:
            await service.extract_source_institution(
                profile.id, "", user, identified=True
            )
    assert caught.value.status_code == 500
    rule.configuration = {"strategy": "unknown"}
    with pytest.raises(HTTPException) as caught:
        await service.find_profile(profile.id, user)
    assert caught.value.status_code == 500


def test_institution_service_is_built_lazily_from_the_repository_session():
    """A property existe para não quebrar repositórios sem sessão (testes).

    Ela só é construída no primeiro acesso, então o construtor continua barato.
    """
    session = SimpleNamespace()
    instance = ReceiptRulesService(SimpleNamespace(session=session))

    built = instance.institution_service

    assert isinstance(built, InstitutionService)
    assert built.repository.session is session
