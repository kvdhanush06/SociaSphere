from django import forms

from .models import Community, CommunityEvent, CommunityResource, CommunityRule

TEXT = {'class': 'form-control'}


class CommunityForm(forms.ModelForm):
    class Meta:
        model = Community
        fields = ('name', 'description', 'visibility', 'avatar', 'cover_image')
        widgets = {
            'name': forms.TextInput(attrs=TEXT),
            'description': forms.Textarea(attrs={**TEXT, 'rows': 4}),
            'visibility': forms.Select(attrs={'class': 'form-select'}),
        }

    def clean_name(self):
        name = self.cleaned_data['name'].strip()
        if len(name) < 3:
            raise forms.ValidationError('Give the community a longer name.')
        return name


class CommunityRuleForm(forms.ModelForm):
    class Meta:
        model = CommunityRule
        fields = ('text',)
        widgets = {'text': forms.TextInput(attrs=TEXT)}


class CommunityEventForm(forms.ModelForm):
    class Meta:
        model = CommunityEvent
        fields = ('title', 'description', 'starts_at', 'ends_at')
        widgets = {
            'title': forms.TextInput(attrs=TEXT),
            'description': forms.Textarea(attrs={**TEXT, 'rows': 3}),
            'starts_at': forms.DateTimeInput(
                attrs={'type': 'datetime-local', 'class': 'form-control'}
            ),
            'ends_at': forms.DateTimeInput(
                attrs={'type': 'datetime-local', 'class': 'form-control'}
            ),
        }

    def clean(self):
        cleaned = super().clean()
        start_time = cleaned.get('starts_at')
        end_time = cleaned.get('ends_at')
        if start_time and end_time and end_time < start_time:
            self.add_error('ends_at', 'The end time has to be after the start time.')
        return cleaned


class CommunityResourceForm(forms.ModelForm):
    class Meta:
        model = CommunityResource
        fields = ('title', 'url', 'note')
        widgets = {
            'title': forms.TextInput(attrs=TEXT),
            'url': forms.URLInput(attrs=TEXT),
            'note': forms.TextInput(attrs=TEXT),
        }
