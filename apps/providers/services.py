"""Provider verification workflow and publishing eligibility."""
from django.db import transaction
from django.utils import timezone

from apps.core.services import log_audit
from .models import ProviderProfile, ProviderVerification

Status = ProviderProfile.Status


def _transition(provider, to_status, actor, notes="", **extra):
    from_status = provider.status
    provider.status = to_status
    for field, value in extra.items():
        setattr(provider, field, value)
    provider.save()
    ProviderVerification.objects.create(
        provider=provider, from_status=from_status, to_status=to_status, acted_by=actor, notes=notes
    )
    log_audit(actor, f"provider.{to_status}", target=provider, description=notes, request=None)
    return provider


def start_review(provider: ProviderProfile, actor, notes: str = ""):
    """Move a pending (or rejected) application into under-review."""
    if provider.status not in (Status.PENDING, Status.REJECTED):
        raise ValueError("Only pending or rejected applications can be moved to review.")
    return _transition(provider, Status.UNDER_REVIEW, actor, notes or "Application under review.")


def approve_provider(provider: ProviderProfile, actor, notes: str = ""):
    if provider.status not in (Status.PENDING, Status.UNDER_REVIEW):
        raise ValueError("Only pending or under-review providers can be approved.")
    provider = _transition(
        provider,
        Status.VERIFIED,
        actor,
        notes or "Provider verified.",
        verified_at=timezone.now(),
        reviewed_by=actor,
        rejection_reason="",
        suspended_reason="",
    )
    from apps.notifications.services import notify

    notify(
        provider.user,
        kind="provider_verification",
        title="Your provider account is verified",
        body="You can now publish vehicles and scheduled trips on Rwanda Vehicle Connect.",
        url="/dashboard/provider/",
    )
    return provider


def reject_provider(provider: ProviderProfile, actor, reason: str):
    if not reason.strip():
        raise ValueError("A rejection reason is required.")
    if provider.status not in (Status.PENDING, Status.UNDER_REVIEW):
        raise ValueError("Only pending or under-review providers can be rejected.")
    provider = _transition(
        provider, Status.REJECTED, actor, reason, reviewed_by=actor, rejection_reason=reason.strip()
    )
    from apps.notifications.services import notify

    notify(
        provider.user,
        kind="provider_verification",
        title="Your provider application needs changes",
        body=f"Reason: {reason.strip()}. You can update your documents and request a new review.",
        url="/dashboard/provider/verification/",
    )
    return provider


def suspend_provider(provider: ProviderProfile, actor, reason: str):
    if not reason.strip():
        raise ValueError("A suspension reason is required.")
    if provider.status != Status.VERIFIED:
        raise ValueError("Only verified providers can be suspended.")
    provider = _transition(provider, Status.SUSPENDED, actor, reason, suspended_reason=reason.strip())
    from apps.notifications.services import notify

    notify(
        provider.user,
        kind="provider_verification",
        title="Your provider account was suspended",
        body=f"Reason: {reason.strip()}. Contact support for a review.",
        url="/dashboard/provider/",
    )
    return provider


def reinstate_provider(provider: ProviderProfile, actor, notes: str = ""):
    if provider.status != Status.SUSPENDED:
        raise ValueError("Only suspended providers can be reinstated.")
    provider = _transition(
        provider,
        Status.VERIFIED,
        actor,
        notes or "Provider reinstated.",
        suspended_reason="",
        verified_at=provider.verified_at or timezone.now(),
    )
    from apps.notifications.services import notify

    notify(
        provider.user,
        kind="provider_verification",
        title="Your provider account is active again",
        body="Your services can be published again.",
        url="/dashboard/provider/",
    )
    return provider


def resubmit_provider(provider: ProviderProfile, actor, notes: str = ""):
    """Provider re-submits a rejected application after fixing its documents."""
    if provider.status != Status.REJECTED:
        raise ValueError("Only rejected applications can be resubmitted.")
    provider = _transition(
        provider, Status.PENDING, actor, notes or "Provider resubmitted the application for review.", rejection_reason=""
    )
    from apps.notifications.services import notify_admins

    notify_admins(
        kind="provider_verification",
        title=f"Provider application resubmitted: {provider.display_name}",
        body="A rejected provider updated the documents and asked for a new review.",
        url=f"/dashboard/admin/providers/{provider.pk}/",
    )
    return provider


def approve_credential(credential, actor, notes: str = ""):
    credential.status = credential.ReviewStatus.VERIFIED
    credential.verified_by = actor
    credential.verified_at = timezone.now()
    credential.review_notes = notes
    credential.save()
    log_audit(actor, "credential.verified", target=credential, description=notes)
    return credential


def reject_credential(credential, actor, notes: str):
    credential.status = credential.ReviewStatus.REJECTED
    credential.verified_by = actor
    credential.verified_at = timezone.now()
    credential.review_notes = notes
    credential.save()
    log_audit(actor, "credential.rejected", target=credential, description=notes)

    from apps.notifications.services import notify

    notify(
        credential.provider.user,
        kind="provider_verification",
        title=f"Document rejected: {credential.title}",
        body=f"Reason: {notes or 'Not specified'}. Upload a corrected document in your dashboard.",
        url="/dashboard/provider/verification/",
    )
    return credential


def compliance_issues(provider: ProviderProfile):
    """Blocking issues that must be resolved before publishing services."""
    issues = []
    if provider.status != Status.VERIFIED:
        issues.append("Your provider account is not verified yet.")
    if provider.status == Status.SUSPENDED:
        issues.append("Your provider account is suspended.")
    for credential in provider.credentials.all():
        if credential.is_expired:
            issues.append(f"Document expired: {credential.title}.")
    return issues


def can_publish(provider: ProviderProfile) -> bool:
    return not compliance_issues(provider)


@transaction.atomic
def add_credential(provider: ProviderProfile, *, credential_type, title, document, document_number="", expiry_date=None, issued_date=None):
    return provider.credentials.create(
        credential_type=credential_type,
        title=title,
        document=document,
        document_number=document_number,
        expiry_date=expiry_date,
        issued_date=issued_date,
    )
