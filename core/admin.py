from django.contrib import admin
from .models import Category, Product
from .models import Pharmacy, Customer, Order, CartItem, WishlistItem, PharmacyProduct, Payout, ContactMessage
from .models import ContactMessage

admin.site.register(Category)
admin.site.register(Product)
admin.site.register(ContactMessage)

@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ('user', 'phone', 'address', 'created_at')
    search_fields = ('user__email', 'user__first_name', 'phone')

@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ('order_number', 'customer', 'product', 'pharmacy', 'status', 'created_at')
    list_filter = ('status', 'fulfillment')
    search_fields = ('order_number', 'customer__user__email')

@admin.register(CartItem)
class CartItemAdmin(admin.ModelAdmin):
    list_display = ('customer', 'product', 'quantity', 'added_at')

@admin.register(WishlistItem)
class WishlistItemAdmin(admin.ModelAdmin):
    list_display = ('customer', 'product', 'added_at')

@admin.register(PharmacyProduct)
class PharmacyProductAdmin(admin.ModelAdmin):
    list_display = ('pharmacy', 'product', 'price', 'stock', 'is_available')
    list_filter = ('pharmacy', 'is_available')

@admin.register(Payout)
class PayoutAdmin(admin.ModelAdmin):
    list_display = ('pharmacy', 'amount', 'reference', 'status', 'created_at', 'paid_at')
    list_filter = ('status',)
    search_fields = ('pharmacy__name', 'reference')