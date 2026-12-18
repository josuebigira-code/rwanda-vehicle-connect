from django import forms


class ContactForm(forms.Form):
    CATEGORY_CHOICES = [
        ("general", "General question"),
        ("booking", "Problem with a booking"),
        ("payment", "Payment problem"),
        ("provider", "Provider question"),
        ("account", "Account question"),
        ("other", "Other"),
    ]
    name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Your full name"}))
    email = forms.EmailField(widget=forms.EmailInput(attrs={"class": "form-control", "placeholder": "you@example.com"}))
    subject = forms.CharField(max_length=200, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "How can we help?"}))
    category = forms.ChoiceField(choices=CATEGORY_CHOICES, widget=forms.Select(attrs={"class": "form-select"}))
    message = forms.CharField(
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 5, "placeholder": "Tell us what happened."})
    )
