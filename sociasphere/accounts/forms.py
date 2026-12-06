from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User

from .models import Profile

TEXT = {'class': 'form-control'}
SELECT = {'class': 'form-select'}
CHECK = {'class': 'form-check-input'}


def _text(label='', **extra):
    widget = forms.TextInput(attrs={**TEXT, **extra})
    return forms.CharField(label=label, required=False, max_length=200, widget=widget)


class SignUpForm(UserCreationForm):
    """Registration form.

    Username and email availability are deliberately reported with the same
    wording, otherwise the form becomes a way to enumerate accounts.
    """

    email = forms.EmailField(label='', widget=forms.EmailInput(attrs={**TEXT, 'placeholder': 'Email address'}))
    first_name = forms.CharField(label='', max_length=100, widget=forms.TextInput(attrs={**TEXT, 'placeholder': 'First name'}))
    last_name = forms.CharField(label='', max_length=100, widget=forms.TextInput(attrs={**TEXT, 'placeholder': 'Last name'}))

    class Meta:
        model = User
        fields = ('username', 'first_name', 'last_name', 'email', 'password1', 'password2')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].widget.attrs.update({**TEXT, 'placeholder': 'Username'})
        self.fields['username'].label = ''
        for name in ('password1', 'password2'):
            self.fields[name].label = ''
        self.fields['password1'].widget.attrs.update({**TEXT, 'placeholder': 'Password'})
        self.fields['password2'].widget.attrs.update({**TEXT, 'placeholder': 'Confirm password'})

    def clean_username(self):
        username = self.cleaned_data['username']
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError('That username or email is not available.')
        return username

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('That username or email is not available.')
        return email


class ProfileEditForm(forms.ModelForm):
    first_name = forms.CharField(required=False, max_length=100, widget=forms.TextInput(attrs=TEXT))
    last_name = forms.CharField(required=False, max_length=100, widget=forms.TextInput(attrs=TEXT))

    class Meta:
        model = Profile
        fields = (
            'profile_image', 'cover_image', 'profile_bio', 'location', 'skills',
            'homepage_link', 'facebook_link', 'instagram_link', 'linkedin_link',
            'theme', 'is_private', 'who_can_follow', 'who_can_message',
            'who_can_mention', 'who_can_comment', 'show_activity',
            'notify_comments', 'notify_likes', 'notify_mentions',
            'notify_messages',
        )
        widgets = {
            'profile_bio': forms.Textarea(attrs={**TEXT, 'rows': 3}),
            'location': forms.TextInput(attrs=TEXT),
            'skills': forms.TextInput(attrs=TEXT),
            'homepage_link': forms.URLInput(attrs={**TEXT, 'placeholder': 'https://'}),
            'facebook_link': forms.URLInput(attrs={**TEXT, 'placeholder': 'https://'}),
            'instagram_link': forms.URLInput(attrs={**TEXT, 'placeholder': 'https://'}),
            'linkedin_link': forms.URLInput(attrs={**TEXT, 'placeholder': 'https://'}),
            'theme': forms.Select(attrs=SELECT),
            'is_private': forms.CheckboxInput(attrs=CHECK),
            'who_can_follow': forms.Select(attrs=SELECT),
            'who_can_message': forms.Select(attrs=SELECT),
            'who_can_mention': forms.Select(attrs=SELECT),
            'who_can_comment': forms.Select(attrs=SELECT),
            'show_activity': forms.CheckboxInput(attrs=CHECK),
            'notify_comments': forms.CheckboxInput(attrs=CHECK),
            'notify_likes': forms.CheckboxInput(attrs=CHECK),
            'notify_mentions': forms.CheckboxInput(attrs=CHECK),
            'notify_messages': forms.CheckboxInput(attrs=CHECK),
        }
        labels = {
            'who_can_follow': 'Who can follow me',
            'who_can_message': 'Who can message me',
            'who_can_mention': 'Who can mention me',
            'who_can_comment': 'Who can comment on my posts',
            'show_activity': 'Show my likes and comments publicly',
            'notify_comments': 'Comments and replies',
            'notify_likes': 'Likes',
            'notify_mentions': 'Mentions',
            'notify_messages': 'Direct messages',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.user_id:
            self.fields['first_name'].initial = self.instance.user.first_name
            self.fields['last_name'].initial = self.instance.user.last_name

    def save(self, commit=True):
        profile = super().save(commit=False)
        user = profile.user
        user.first_name = self.cleaned_data.get('first_name', '')
        user.last_name = self.cleaned_data.get('last_name', '')
        user.save(update_fields=['first_name', 'last_name'])
        if commit:
            profile.save()
        return profile
