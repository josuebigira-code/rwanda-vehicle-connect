from django import forms


class ReviewForm(forms.Form):
    RATING_CHOICES = [(5, "Excellent"), (4, "Good"), (3, "Okay"), (2, "Poor"), (1, "Very bad")]
    rating = forms.TypedChoiceField(
        choices=RATING_CHOICES, coerce=int, widget=forms.RadioSelect(attrs={"class": "form-check-input"}), label="Your rating"
    )
    title = forms.CharField(
        max_length=150, required=False,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Summarise your experience (optional)"}),
    )
    comment = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 3, "placeholder": "Tell other customers what to expect (optional)"}),
    )


class ReviewReplyForm(forms.Form):
    reply = forms.CharField(
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Reply publicly to this review"}),
        label="Reply",
    )
