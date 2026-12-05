from django import forms

from .models import Comment, Poll, PollOption, Post

MAX_POLL_OPTIONS = 4


class PostForm(forms.ModelForm):
    body = forms.CharField(
        required=True,
        max_length=2000,
        strip=True,
        label='',
        widget=forms.Textarea(
            attrs={
                'placeholder': "What's happening?",
                'class': 'form-control',
                'rows': 3,
                'maxlength': 2000,
            }
        ),
    )
    visibility = forms.ChoiceField(
        choices=Post.Visibility.choices,
        required=False,
        widget=forms.Select(attrs={'class': 'form-select form-select-sm'}),
    )
    state = forms.ChoiceField(
        choices=Post.State.choices,
        required=False,
        widget=forms.HiddenInput(),
    )
    scheduled_at = forms.DateTimeField(
        required=False,
        widget=forms.DateTimeInput(
            attrs={'type': 'datetime-local', 'class': 'form-control form-control-sm'}
        ),
        input_formats=['%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M'],
    )

    class Meta:
        model = Post
        fields = ('body', 'visibility', 'state', 'scheduled_at')

    def clean_state(self):
        # Removed posts are a moderator decision, not something a user picks.
        allowed = (Post.State.DRAFT, Post.State.SCHEDULED, Post.State.PUBLISHED)
        state = self.cleaned_data.get('state') or Post.State.PUBLISHED
        return state if state in allowed else Post.State.PUBLISHED

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('state') == Post.State.SCHEDULED and not cleaned.get('scheduled_at'):
            self.add_error('scheduled_at', 'Scheduled posts need a date and a time.')
        return cleaned


class CommentForm(forms.ModelForm):
    body = forms.CharField(
        required=True,
        max_length=1000,
        strip=True,
        label='',
        widget=forms.Textarea(
            attrs={
                'placeholder': 'Write a comment',
                'class': 'form-control form-control-sm',
                'rows': 2,
                'maxlength': 1000,
            }
        ),
    )

    class Meta:
        model = Comment
        fields = ('body',)


class PollForm(forms.Form):
    """Options arrive as repeating ``option`` fields."""

    option = forms.CharField(max_length=100, required=False)
    expires_at = forms.DateTimeField(
        required=False,
        widget=forms.DateTimeInput(
            attrs={'type': 'datetime-local', 'class': 'form-control form-control-sm'}
        ),
    )

    def clean_option(self):
        return [item.strip() for item in self.data.getlist('option') if item.strip()]

    def clean(self):
        cleaned = super().clean()
        options = cleaned.get('option') or []
        if options and len(options) < 2:
            self.add_error('option', 'A poll needs at least 2 options.')
        elif len(options) > MAX_POLL_OPTIONS:
            self.add_error('option', 'A poll allows at most 4 options.')
        cleaned['option'] = options
        return cleaned

    def has_options(self):
        return bool(self.cleaned_data.get('option'))

    def save_for_post(self, post):
        options = self.cleaned_data.get('option') or []
        if not options:
            return None
        poll = Poll.objects.create(
            post=post, expires_at=self.cleaned_data.get('expires_at')
        )
        PollOption.objects.bulk_create(
            [PollOption(poll=poll, text=text) for text in options]
        )
        return poll