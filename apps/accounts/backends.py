"""Custom authentication backends for DeltaCrown."""
from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db.models import Q


class EmailOrUsernameBackend(ModelBackend):
    """
    Authenticate using either username or email address.
    This allows users to log in with either their username or email.
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None or password is None:
            return None

        identifier = username.strip()
        if not identifier:
            return None

        UserModel = get_user_model()

        try:
            # Try to find user by username or email (case-insensitive)
            user = UserModel.objects.get(
                Q(username__iexact=identifier) | Q(email__iexact=identifier)
            )
        except UserModel.DoesNotExist:
            # Run the default password hasher once to reduce timing
            # difference between existing and non-existing users
            UserModel().set_password(password)
            return None
        except UserModel.MultipleObjectsReturned:
            # Never guess between duplicate-email rows; only an exact unique username matches.
            exact_by_username = list(UserModel.objects.filter(username__iexact=identifier)[:2])
            if len(exact_by_username) != 1:
                UserModel().set_password(password)
                return None
            user = exact_by_username[0]

        # Check password and verify user is active
        if user.check_password(password) and self.user_can_authenticate(user):
            # Phase 3B: Block login for users with scheduled deletions
            try:
                from apps.accounts.models import AccountDeletionRequest
                if hasattr(user, 'deletion_request'):
                    if user.deletion_request.status == AccountDeletionRequest.Status.SCHEDULED:
                        # Deny authentication for scheduled deletion users
                        return None
            except Exception:
                # If deletion_request doesn't exist or any error, allow authentication
                pass
            
            return user

        return None
