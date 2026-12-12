"""Preserve ownership of verified provider identities during concurrent linking."""

from django.db import transaction

from apps.user_profile.models import GameOAuthConnection, ProviderAccount


class ProviderIdentityInUse(Exception):
    pass


LOCKED_IDENTITY_MESSAGE = (
    "A game passport is verified or locked to a different account and can't be changed "
    "by signing in. Contact support."
)


def replaces_locked_identity(passport, *, provider, id_field, account_id, identity_key):
    """True when this sign-in would swap a verified or locked passport to another account.

    Signing in again with the already linked account (renames included) is not a swap.
    """
    linked_id = ((passport.provider_data or {}).get(provider) or {}).get(id_field)
    same = (
        linked_id == account_id if linked_id
        # Older links have no provider_data: trust the same text or the recorded connection.
        else (passport.identity_key or "").casefold() == identity_key.casefold()
        or GameOAuthConnection.objects.filter(
            game_profile=passport,
            provider_account__provider=provider,
            provider_account__provider_account_id=account_id,
        ).exists()
    )
    return not same and (passport.verification_status == "VERIFIED" or passport.is_identity_locked())


@transaction.atomic
def claim_provider_account(*, user, provider, provider_account_id, provider_data):
    # get_or_create's unique-key retry may return the competing user's row.
    # Never pass a new user in update_or_create defaults: that can transfer it.
    account, created = ProviderAccount.objects.get_or_create(
        provider=provider,
        provider_account_id=provider_account_id,
        defaults={"user": user, "provider_data": provider_data},
    )
    account = ProviderAccount.objects.select_for_update().get(pk=account.pk)
    if account.user_id != user.pk:
        raise ProviderIdentityInUse("Provider identity belongs to another user")
    if not created:
        account.provider_data = provider_data
        account.save(update_fields=["provider_data", "updated_at"])
    return account
