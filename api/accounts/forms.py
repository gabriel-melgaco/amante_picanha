from django import forms

FORBIDDEN_SIGNUP_FIELDS = frozenset(
    {
        "id",
        "pk",
        "user_id",
        "username",
        "is_staff",
        "is_superuser",
        "is_active",
        "groups",
        "user_permissions",
        "verified",
    }
)


class ForbiddenFieldsSignupForm(forms.Form):
    """Reject privileged or identity fields before allauth saves a user."""

    def clean(self):
        cleaned_data = super().clean()
        forbidden = FORBIDDEN_SIGNUP_FIELDS.intersection(self.data)
        if forbidden:
            raise forms.ValidationError(
                "Este cadastro contém campos não permitidos."
            )
        return cleaned_data

    def signup(self, request, user):
        pass
