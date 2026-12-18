from django import forms


class StartConversationForm(forms.Form):
    subject = forms.CharField(
        max_length=200,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "What is your question about?"}),
    )
    body = forms.CharField(
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 4, "placeholder": "Write your message..."})
    )


class ReplyForm(forms.Form):
    body = forms.CharField(
        label="",
        widget=forms.Textarea(
            attrs={"class": "form-control", "rows": 3, "placeholder": "Write a reply...", "required": True}
        ),
    )
