from django import forms

from .models import PharmacyProduct, Product


class PharmacyProductForm(forms.ModelForm):
    class Meta:
        model = PharmacyProduct
        fields = ['product', 'price', 'stock', 'is_available']
        labels = {'is_available': 'Show this product to customers'}

    def __init__(self, *args, pharmacy=None, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            # Editing: the product itself can't be changed
            self.fields['product'].disabled = True
        else:
            # Adding: only offer products this pharmacy hasn't listed yet
            listed = PharmacyProduct.objects.filter(pharmacy=pharmacy).values_list('product_id', flat=True)
            self.fields['product'].queryset = Product.objects.exclude(pk__in=listed).order_by('name')
            self.fields['product'].empty_label = 'Select a product'

    def clean_price(self):
        price = self.cleaned_data['price']
        if price <= 0:
            raise forms.ValidationError('Price must be greater than zero.')
        return price