from django.db import models
from django.conf import settings
from django.db import models
from django.utils import timezone
import uuid

class Category(models.Model):
    name = models.CharField(max_length=100)
    slug = models.SlugField(unique=True)

    def __str__(self):
        return self.name

class Product(models.Model):
    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name='products')
    name = models.CharField(max_length=200)
    sub_category = models.CharField(max_length=100) # e.g., "Baby Feeding"
    price = models.DecimalField(max_digits=10, decimal_places=2)
    image = models.ImageField(upload_to='products/')
    rating = models.DecimalField(max_digits=3, decimal_places=1, default=5.0)

    def __str__(self):
        return self.name

    created_by = models.ForeignKey('Pharmacy', null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name='created_products')

class Pharmacy(models.Model):
    ROLES = [
        ('owner', 'Owner'),
        ('pharmacist', 'Pharmacist-in-Charge'),
        ('manager', 'Manager'),
        ('representative', 'Authorized Representative'),
    ]
    TYPES = [
        ('independent_retail', 'Independent Retail Pharmacy'),
        ('chain_branch', 'Chain Branch'),
        ('hospital', 'Hospital Pharmacy'),
        ('clinic', 'Clinic Pharmacy'),
    ]
    SETTLEMENT = [
        ('bank_transfer', 'Bank Transfer (PESONet / InstaPay)'),
        ('gcash', 'GCash Merchant'),
        ('maya', 'Maya Business'),
    ]

    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='pharmacy')

    # Step 1
    role = models.CharField(max_length=20, choices=ROLES)
    phone = models.CharField(max_length=20)

    # Step 2
    name = models.CharField(max_length=150)
    pharmacy_type = models.CharField(max_length=20, choices=TYPES)
    tin = models.CharField(max_length=20)
    street_address = models.CharField(max_length=255)
    location_pin = models.CharField(max_length=255)

    # Step 3
    lto_number = models.CharField(max_length=50)
    lto_expiry = models.DateField()
    lto_copy = models.FileField(upload_to='pharmacy_docs/')
    prc_id = models.FileField(upload_to='pharmacy_docs/')
    business_permit = models.FileField(upload_to='pharmacy_docs/')

    # Step 4
    settlement_method = models.CharField(max_length=20, choices=SETTLEMENT)
    provider = models.CharField(max_length=30)
    account_name = models.CharField(max_length=150)
    account_number = models.CharField(max_length=30)
    payout_proof = models.FileField(upload_to='pharmacy_docs/', blank=True)
    terms_agreed = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    @property
    def masked_account_number(self):
        return f'•••• {self.account_number[-4:]}' if self.account_number else ''

    # Delivery
    offers_delivery = models.BooleanField(default=False)
    delivery_radius_km = models.DecimalField(max_digits=5, decimal_places=1, default=5)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

class Customer(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='customer')
    phone = models.CharField(max_length=20)
    address = models.CharField(max_length=255)
    profile_picture = models.ImageField(upload_to='profile_pics/', blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.user.first_name or self.user.email

    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    @property
    def unread_count(self):
        return self.notifications.filter(is_read=False).count()

class Order(models.Model):
    STATUS = [
        ('to_pay_onsite', 'To Pay Onsite'),
        ('to_deliver', 'To Deliver'),
        ('to_receive', 'To Receive'),
        ('returns', 'Returns'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
    ]
    FULFILLMENT = [
        ('pickup', 'On-Site Pickup'),
        ('delivery', 'Delivery'),
    ]

    order_number = models.CharField(max_length=20, unique=True, editable=False)
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='orders')
    pharmacy = models.ForeignKey(Pharmacy, on_delete=models.PROTECT, related_name='orders')
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='orders')
    quantity = models.PositiveIntegerField(default=1)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)  # price at the time of ordering
    fulfillment = models.CharField(max_length=10, choices=FULFILLMENT, default='pickup')
    status = models.CharField(max_length=20, choices=STATUS, default='to_pay_onsite')
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True) 
    delivery_address = models.CharField(max_length=255, blank=True)
    delivery_distance_km = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    @property
    def total(self):
        return self.unit_price * self.quantity

    def save(self, *args, **kwargs):
        creating = self._state.adding
        if creating and not self.order_number:
            self.order_number = uuid.uuid4().hex[:12]  # temporary, replaced below
        super().save(*args, **kwargs)
        if creating:
            # e.g. MC-2026-00123
            self.order_number = f"MC-{self.created_at.year}-{self.pk:05d}"
            super().save(update_fields=['order_number'])

    def __str__(self):
        return self.order_number

class CartItem(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='cart_items')
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='cart_items')
    listing = models.ForeignKey('PharmacyProduct', null=True, blank=True,
                                on_delete=models.CASCADE, related_name='cart_items')
    quantity = models.PositiveIntegerField(default=1)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-added_at']
        constraints = [
            models.UniqueConstraint(fields=['customer', 'listing'], name='unique_cart_listing'),
        ]

    @property
    def unit_price(self):
        return self.listing.price if self.listing_id else self.product.price

    @property
    def subtotal(self):
        return self.unit_price * self.quantity

    def __str__(self):
        return f'{self.product.name} x{self.quantity}'


class WishlistItem(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='wishlist_items')
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='wishlist_items')
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-added_at']
        constraints = [
            models.UniqueConstraint(fields=['customer', 'product'], name='unique_wishlist_item'),
        ]

    def __str__(self):
        return self.product.name

class PharmacyProduct(models.Model):
    LOW_STOCK = 10  # at or below this counts as "low"

    pharmacy = models.ForeignKey(Pharmacy, on_delete=models.CASCADE, related_name='stock')
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='listings')
    price = models.DecimalField(max_digits=10, decimal_places=2)
    stock = models.PositiveIntegerField(default=0)
    is_available = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['product__name']
        constraints = [
            models.UniqueConstraint(fields=['pharmacy', 'product'], name='unique_pharmacy_product'),
        ]

    @property
    def is_out(self):
        return self.stock == 0

    @property
    def is_low(self):
        return 0 < self.stock <= self.LOW_STOCK

    @property
    def can_edit_product(self):
        """A pharmacy may edit a product's details only if it created it and nobody else sells it."""
        return (self.product.created_by_id == self.pharmacy_id
                and self.product.listings.count() == 1)

    def __str__(self):
        return f'{self.pharmacy.name}: {self.product.name}'

    @property
    def masked_account_number(self):
        return f'•••• {self.account_number[-4:]}' if self.account_number else ''

class Payout(models.Model):
    STATUS = [('pending', 'Pending'), ('paid', 'Paid')]

    pharmacy = models.ForeignKey(Pharmacy, on_delete=models.PROTECT, related_name='payouts')
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reference = models.CharField(max_length=60, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if self.status == 'paid' and not self.paid_at:
            self.paid_at = timezone.now()
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.pharmacy.name}: ₱{self.amount}'

class Notification(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='notifications')
    order = models.ForeignKey(Order, null=True, blank=True,
                            on_delete=models.CASCADE, related_name='notifications')
    title = models.CharField(max_length=100)
    message = models.CharField(max_length=255)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-pk']

    def __str__(self):
        return self.title

class ContactMessage(models.Model):
    name = models.CharField(max_length=100)
    email = models.EmailField()
    subject = models.CharField(max_length=150)
    message = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.name}: {self.subject}'