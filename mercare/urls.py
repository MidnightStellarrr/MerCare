from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import path
from core import views

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', views.home, name='home'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('registerCustomer/', views.registerCustomer, name='registerCustomer'),
    path('step1/', views.step1, name='step1'),
    path('step2/', views.step2, name='step2'),
    path('step3/', views.step3, name='step3'),
    path('step4/', views.step4, name='step4'),
    path('categoriesPage/', views.categoriesPage, name='categoriesPage'),
    path('category/<str:category_slug>/', views.category_detail, name='category_detail'),
    path('account/orders/', views.account_orders, name='account_orders'),
    path('account/orders/<int:order_id>/cancel/', views.cancel_order, name='cancel_order'),
    path('account/profile/', views.account_profile, name='account_profile'),
    path('account/cart/', views.account_cart, name='account_cart'),
    path('account/cart/add/<int:listing_id>/', views.cart_add, name='cart_add'),
    path('account/cart/update/<int:item_id>/', views.cart_update, name='cart_update'),
    path('account/cart/remove/<int:item_id>/', views.cart_remove, name='cart_remove'),
    path('account/wishlist/', views.account_wishlist, name='account_wishlist'),
    path('account/wishlist/toggle/<int:product_id>/', views.wishlist_toggle, name='wishlist_toggle'),
    path('dashboard/', views.dashboard_home, name='dashboard_home'),
    path('dashboard/inventory/', views.dashboard_inventory, name='dashboard_inventory'),
    path('dashboard/inventory/add/', views.inventory_add, name='inventory_add'),
    path('dashboard/inventory/<int:item_id>/edit/', views.inventory_edit, name='inventory_edit'),
    path('dashboard/inventory/<int:item_id>/toggle/', views.inventory_toggle, name='inventory_toggle'),
    path('dashboard/inventory/<int:item_id>/delete/', views.inventory_delete, name='inventory_delete'),
    path('dashboard/orders/', views.dashboard_orders, name='dashboard_orders'),
    path('dashboard/orders/<int:order_id>/update/', views.order_update, name='order_update'),
    path('dashboard/payouts/', views.dashboard_payouts, name='dashboard_payouts'),
    path('dashboard/store/', views.dashboard_store, name='dashboard_store'),
    path('dashboard/inventory/new/', views.product_new, name='product_new'),
    path('dashboard/inventory/<int:item_id>/product/', views.product_edit, name='product_edit'),
    path('api/geocode/', views.geocode_view, name='geocode'),
    path('checkout/', views.checkout, name='checkout'),
    path('checkout/location/', views.checkout_location, name='checkout_location'),
    path('search/', views.search_products, name='search'),
    path('find-pharmacy/', views.find_pharmacy, name='find_pharmacy'),
    path('account/notifications/', views.account_notifications, name='account_notifications'),
    path('about/', views.about_page, name='about'),
    path('contact/', views.contact_page, name='contact'),
    path('dashboard/orders/<int:order_id>/', views.order_detail, name='order_detail'),
    path('account/orders/<int:order_id>/', views.account_order_detail, name='account_order_detail'),
]

# Serve uploaded files (product images, pharmacy documents) in development
urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)