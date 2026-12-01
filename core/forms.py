import re

from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone
from decimal import Decimal

from .models import Category, Pharmacy, PharmacyProduct, Product, ContactMessage

SETTLEMENT_PROVIDERS = {
    'bank_transfer': ['BDO', 'BPI', 'Metrobank', 'UnionBank', 'Landbank'],
    'gcash': ['GCash'],
    'maya': ['Maya'],
}
ALL_PROVIDERS = [p for group in SETTLEMENT_PROVIDERS.values() for p in group]

DOC_TYPES = {'application/pdf', 'image/jpeg', 'image/png'}
DOC_EXT = ('.pdf', '.jpg', '.jpeg', '.png')
DOC_MAX = 5 * 1024 * 1024  # 5 MB


class PharmacyProductForm(forms.ModelForm):
    class Meta:
        model = PharmacyProduct
        fields = ['product', 'price', 'stock', 'is_available']
        labels = {'is_available': 'Show this product to customers'}

    def __init__(self, *args, pharmacy=None, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields['product'].disabled = True
        else:
            listed = PharmacyProduct.objects.filter(pharmacy=pharmacy).values_list('product_id', flat=True)
            self.fields['product'].queryset = Product.objects.exclude(pk__in=listed).order_by('name')
            self.fields['product'].empty_label = 'Select a product'

    def clean_price(self):
        price = self.cleaned_data['price']
        if price <= 0:
            raise forms.ValidationError('Price must be greater than zero.')
        return price


class StoreProfileForm(forms.ModelForm):
    fullname = forms.CharField(max_length=150, label='Full name')

    class Meta:
        model = Pharmacy
        fields = ['name', 'pharmacy_type', 'street_address', 'location_pin', 'role', 'phone']
        labels = {
            'name': 'Pharmacy name',
            'pharmacy_type': 'Pharmacy type',
            'street_address': 'Street address / building / unit no',
            'location_pin': 'Exact store location pin',
            'role': 'Role / position',
            'phone': 'Phone no.',
        }


class LicenseRenewalForm(forms.Form):
    lto_number = forms.CharField(max_length=50, label='FDA LTO number')
    lto_expiry = forms.DateField(
        label='FDA LTO expiration date',
        widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
    )
    lto_copy = forms.FileField(required=False, label='New LTO certificate copy')

    def __init__(self, *args, pharmacy, **kwargs):
        super().__init__(*args, **kwargs)
        self.pharmacy = pharmacy

    def clean_lto_expiry(self):
        expiry = self.cleaned_data['lto_expiry']
        if expiry <= timezone.localdate():
            raise ValidationError('The expiration date must be in the future.')
        return expiry

    def clean_lto_copy(self):
        f = self.cleaned_data.get('lto_copy')
        if f and not (f.content_type in DOC_TYPES and f.name.lower().endswith(DOC_EXT) and f.size <= DOC_MAX):
            raise ValidationError('Upload a PDF, JPG, or PNG up to 5MB.')
        return f

    def clean(self):
        cleaned = super().clean()
        expiry, f = cleaned.get('lto_expiry'), cleaned.get('lto_copy')
        if expiry and expiry != self.pharmacy.lto_expiry and not f and 'lto_copy' not in self.errors:
            self.add_error('lto_copy', 'Upload the renewed certificate when you change the expiration date.')
        return cleaned


class PayoutAccountForm(forms.ModelForm):
    provider = forms.ChoiceField(choices=[('', 'Select provider')] + [(p, p) for p in ALL_PROVIDERS])
    current_password = forms.CharField(
        label='Confirm with your password',
        widget=forms.PasswordInput(attrs={'autocomplete': 'current-password'}),
    )

    class Meta:
        model = Pharmacy
        fields = ['settlement_method', 'provider', 'account_name', 'account_number']
        labels = {
            'settlement_method': 'Settlement method',
            'account_name': 'Account name',
            'account_number': 'Account / mobile number',
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        number = self.fields['account_number']
        number.required = False   # blank = keep the current number
        number.widget.attrs['placeholder'] = f'Currently {self.instance.masked_account_number} (leave blank to keep)'
        self.initial['account_number'] = ''   # never print the full number in the page

    def clean_account_number(self):
        raw = re.sub(r'[\s-]', '', self.cleaned_data.get('account_number', ''))
        if not raw:
            return self.instance.account_number
        if not raw.isdigit() or not 6 <= len(raw) <= 20:
            raise ValidationError('Enter digits only (6 to 20 digits).')
        return raw

    def clean_current_password(self):
        password = self.cleaned_data['current_password']
        if not self.user.check_password(password):
            raise ValidationError('Incorrect password.')
        return password

    def clean(self):
        cleaned = super().clean()
        method, provider = cleaned.get('settlement_method'), cleaned.get('provider')
        if method and provider and provider not in SETTLEMENT_PROVIDERS.get(method, []):
            self.add_error('provider', 'This provider is not available for the selected settlement method.')
        return cleaned

IMAGE_TYPES = {'image/jpeg', 'image/png', 'image/webp'}
IMAGE_MAX = 2 * 1024 * 1024  # 2 MB


def check_product_image(image):
    content_type = getattr(image, 'content_type', None)
    if content_type is None:        # the image that's already saved, nothing new uploaded
        return image
    if content_type not in IMAGE_TYPES:
        raise ValidationError('Upload a JPG, PNG, or WebP image.')
    if image.size > IMAGE_MAX:
        raise ValidationError('The image must be 2MB or smaller.')
    return image


def check_product_name(name, exclude_pk=None):
    name = ' '.join(name.split())
    clash = Product.objects.filter(name__iexact=name)
    if exclude_pk:
        clash = clash.exclude(pk=exclude_pk)
    if clash.exists():
        raise ValidationError(
            'A product with this name is already in the catalog. '
            'Use "Add from Catalog" and pick it from the list instead.')
    return name


class NewProductForm(forms.Form):
    category = forms.ModelChoiceField(queryset=Category.objects.order_by('name'),
                                    empty_label='Select a category')
    name = forms.CharField(max_length=200, label='Product name')
    sub_category = forms.CharField(max_length=100, label='Sub-category')
    image = forms.ImageField(label='Product photo')
    price = forms.DecimalField(max_digits=10, decimal_places=2,
                                min_value=Decimal('0.01'), label='Your price (₱)')
    stock = forms.IntegerField(min_value=0, initial=0, label='Stock on hand')
    is_available = forms.BooleanField(required=False, initial=True,
                                    label='Show this product to customers')

    def clean_name(self):
        return check_product_name(self.cleaned_data['name'])

    def clean_image(self):
        return check_product_image(self.cleaned_data['image'])

    def save(self, pharmacy):
        d = self.cleaned_data
        product = Product.objects.create(
            category=d['category'], name=d['name'], sub_category=d['sub_category'],
            price=d['price'], image=d['image'], rating=0, created_by=pharmacy,
        )
        return PharmacyProduct.objects.create(
            pharmacy=pharmacy, product=product, price=d['price'],
            stock=d['stock'], is_available=d['is_available'],
        )


class ProductDetailsForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = ['category', 'name', 'sub_category', 'image']
        widgets = {'image': forms.FileInput}
        labels = {'sub_category': 'Sub-category', 'name': 'Product name', 'image': 'Product photo'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['category'].queryset = Category.objects.order_by('name')

    def clean_name(self):
        return check_product_name(self.cleaned_data['name'], self.instance.pk)

    def clean_image(self):
        return check_product_image(self.cleaned_data['image'])

class DeliverySettingsForm(forms.ModelForm):
    class Meta:
        model = Pharmacy
        fields = ['offers_delivery', 'delivery_radius_km', 'latitude', 'longitude']
        widgets = {'latitude': forms.HiddenInput, 'longitude': forms.HiddenInput}
        labels = {'offers_delivery': 'We deliver to customers', 'delivery_radius_km': 'Delivery radius (km)'}

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('offers_delivery'):
            radius = cleaned.get('delivery_radius_km')
            if radius is None or radius <= 0:
                self.add_error('delivery_radius_km', 'Enter a radius greater than zero.')
            if cleaned.get('latitude') is None or cleaned.get('longitude') is None:
                self.add_error(None, 'Drop a pin on the map to set your store location before turning delivery on.')
        return cleaned

class ContactForm(forms.ModelForm):
    class Meta:
        model = ContactMessage
        fields = ['name', 'email', 'subject', 'message']
        widgets = {
            'name': forms.TextInput(attrs={'placeholder': 'Your name'}),
            'email': forms.EmailInput(attrs={'placeholder': 'you@example.com'}),
            'subject': forms.TextInput(attrs={'placeholder': 'What is this about?'}),
            'message': forms.Textarea(attrs={'placeholder': 'Write your message', 'rows': 6}),
        }