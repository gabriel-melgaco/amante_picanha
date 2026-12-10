import getpass

from django.contrib.auth.models import Group, Permission
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import IntegrityError, OperationalError, ProgrammingError, transaction

from allauth.account.models import EmailAddress

from accounts.constants import ADMIN_GROUP_NAME, ADMIN_PERMISSION_CODENAME
from accounts.managers import normalize_email
from accounts.models import User
from accounts.permissions import has_admin_grant


class Command(BaseCommand):
    help = (
        "Provisiona uma conta com acesso ao painel administrativo React. "
        "A conta precisa confirmar o e-mail antes de entrar no painel."
    )

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument(
            "--promote-existing",
            action="store_true",
            help=(
                "Concede o acesso administrativo a uma conta existente que "
                "ainda não pertence ao grupo administrativo."
            ),
        )

    def handle(self, *args, **options):
        email = self._normalize_and_validate_email(options["email"])
        permission = self._admin_permission()

        existing = User.objects.filter(email__iexact=email).first()
        if existing is not None:
            self._handle_existing(
                existing.pk,
                email,
                permission,
                options["promote_existing"],
            )
            return

        self._ensure_no_email_collision(email)
        password = self._prompt_password()
        self._validate_password(email, password)
        self._create_user(email, password, permission)

    def _normalize_and_validate_email(self, email):
        normalized = normalize_email(email)
        if not normalized:
            raise CommandError("Informe um e-mail.")
        try:
            validate_email(normalized)
        except ValidationError as exc:
            raise CommandError("E-mail inválido.") from exc
        return normalized

    def _admin_permission(self):
        try:
            return Permission.objects.get(
                content_type__app_label="accounts",
                content_type__model="user",
                codename=ADMIN_PERMISSION_CODENAME,
            )
        except Permission.DoesNotExist as exc:
            raise CommandError(
                "A permissão accounts.%s não existe. Execute as migrations "
                "(python manage.py migrate) antes de criar o administrador."
                % ADMIN_PERMISSION_CODENAME
            ) from exc
        except (OperationalError, ProgrammingError) as exc:
            raise CommandError(
                "O banco ainda não está preparado. Execute as migrations "
                "(python manage.py migrate) antes de criar o administrador."
            ) from exc

    def _prompt_password(self):
        password = getpass.getpass("Senha: ")
        if not password:
            raise CommandError("A senha não pode ser vazia.")
        confirmation = getpass.getpass("Confirme a senha: ")
        if password != confirmation:
            raise CommandError("A confirmação da senha não confere.")
        return password

    def _validate_password(self, email, password):
        try:
            validate_password(password, user=User(email=email))
        except ValidationError as exc:
            raise CommandError("Senha inválida: " + " ".join(exc.messages)) from exc

    def _ensure_no_email_collision(self, email, user=None):
        users = User.objects.filter(email__iexact=email)
        addresses = EmailAddress.objects.filter(email__iexact=email)
        if user is not None:
            users = users.exclude(pk=user.pk)
            addresses = addresses.exclude(user_id=user.pk)
        if users.exists() or addresses.exists():
            raise CommandError(
                "O e-mail já pertence a outra identidade. Nenhuma alteração foi feita."
            )

    def _ensure_group(self, permission):
        group = (
            Group.objects.select_for_update()
            .filter(name=ADMIN_GROUP_NAME)
            .first()
        )
        if group is None:
            try:
                with transaction.atomic():
                    group = Group.objects.create(name=ADMIN_GROUP_NAME)
            except IntegrityError:
                group = (
                    Group.objects.select_for_update()
                    .get(name=ADMIN_GROUP_NAME)
                )
            else:
                group.permissions.add(permission)
                return group

        if not group.permissions.filter(pk=permission.pk).exists():
            raise CommandError(
                "O grupo %r existe sem a permissão administrativa %s. "
                "A configuração do grupo foi alterada ou a permissão foi "
                "revogada; nenhuma alteração foi feita. Corrija o grupo "
                "explicitamente antes de provisionar administradores."
                % (ADMIN_GROUP_NAME, ADMIN_PERMISSION_CODENAME)
            )
        return group

    def _ensure_primary_email(self, user, email):
        addresses = list(
            EmailAddress.objects.select_for_update().filter(user=user)
        )
        primaries = [address for address in addresses if address.primary]
        matching = [
            address
            for address in addresses
            if normalize_email(address.email) == email
        ]

        if len(primaries) > 1 or len(matching) > 1:
            raise CommandError(
                "O estado dos e-mails da conta é inconsistente. "
                "Nenhuma alteração foi feita."
            )
        if primaries:
            if normalize_email(primaries[0].email) != email:
                raise CommandError(
                    "O e-mail primário da conta não corresponde ao e-mail "
                    "informado. Nenhuma alteração foi feita."
                )
            return

        if matching:
            matching[0].set_as_primary(conditional=True)
            return

        address = EmailAddress.objects.add_email(
            None,
            user,
            email,
            confirm=False,
        )
        address.set_as_primary(conditional=True)

    def _create_user(self, email, password, permission):
        try:
            with transaction.atomic():
                self._ensure_no_email_collision(email)
                group = self._ensure_group(permission)
                user = User.objects.create_user(email, password)
                self._ensure_primary_email(user, email)
                user.groups.add(group)
        except IntegrityError as exc:
            raise CommandError(
                "Não foi possível criar a conta por conflito de identidade ou "
                "grupo. Nenhuma alteração foi mantida."
            ) from exc

        self.stdout.write(
            self.style.SUCCESS(
                "Administrador React criado: %s. O e-mail principal ainda "
                "precisa ser confirmado." % email
            )
        )

    def _handle_existing(self, user_id, email, permission, promote_existing):
        try:
            with transaction.atomic():
                user = (
                    User.objects.select_for_update()
                    .filter(pk=user_id)
                    .first()
                )
                if user is None:
                    raise CommandError(
                        "A conta mudou durante a operação. Nenhuma alteração "
                        "foi feita; tente novamente."
                    )
                if normalize_email(user.email) != email:
                    raise CommandError(
                        "A identidade da conta mudou durante a operação: o "
                        "e-mail atual difere do e-mail solicitado. Nenhuma "
                        "alteração foi feita; confira a conta antes de repetir."
                    )
                if not user.is_active:
                    raise CommandError(
                        "A conta está inativa. Reative-a manualmente antes de "
                        "conceder acesso administrativo."
                    )
                if has_admin_grant(user):
                    self.stdout.write(
                        "A conta já possui acesso administrativo; nada foi alterado."
                    )
                    return
                if not promote_existing:
                    raise CommandError(
                        "A conta já existe e ainda não possui acesso "
                        "administrativo. Use --promote-existing para conceder."
                    )

                self._ensure_no_email_collision(email, user=user)
                group = self._ensure_group(permission)
                self._ensure_primary_email(user, email)
                user.groups.add(group)
        except IntegrityError as exc:
            raise CommandError(
                "Não foi possível conceder o acesso por conflito de identidade "
                "ou grupo. Nenhuma alteração foi mantida."
            ) from exc

        self.stdout.write(
            self.style.SUCCESS(
                "Acesso administrativo concedido: %s. O e-mail principal "
                "mantém o estado de verificação existente." % email
            )
        )
