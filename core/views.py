import datetime
import uuid
from functools import wraps
from django.utils import timezone
from decimal import Decimal, InvalidOperation
from django.core.paginator import Paginator
from django.db.models import F
from django.http import JsonResponse
from django.urls import reverse
from .services import delivery_check, geocode
from django.db.models import Q

from django.db.models import Count, DecimalField, F, Sum

from .forms import (PharmacyProductForm, StoreProfileForm, LicenseRenewalForm,
                    PayoutAccountForm, SETTLEMENT_PROVIDERS,
                    NewProductForm, ProductDetailsForm, DeliverySettingsForm, ContactForm)
from django.contrib.auth import (authenticate, get_user_model, login, logout, update_session_auth_hash)
from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.db import transaction
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from PIL import Image
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.utils.http import url_has_allowed_host_and_scheme

from .models import (Pharmacy, Customer, Order, Product, CartItem, WishlistItem,
                    PharmacyProduct, Payout, Notification)
User = get_user_model()

T = 'registration/register_pharmacy/'
ALLOWED_TYPES = {'application/pdf', 'image/jpeg', 'image/png'}
ALLOWED_EXT = ('.pdf', '.jpg', '.jpeg', '.png')
MAX_SIZE = 5 * 1024 * 1024  # 5 MB


# ---------- Basic pages ----------

def home(request):
    return render(request, 'landingPage.html')

def buyable_listings():
    """What customers can buy: available, in stock, from pharmacies with a valid license."""
    return PharmacyProduct.objects.filter(
        is_available=True,
        stock__gt=0,
        pharmacy__lto_expiry__gte=timezone.localdate(),
    )


def categoriesPage(request):
    rows = (buyable_listings()
            .order_by()   # clears the default ordering so the grouping is correct
            .values('product__category__slug')
            .annotate(total=Count('pk')))

    # Templates can't read names with hyphens, so pain-relief becomes pain_relief
    counts = {row['product__category__slug'].replace('-', '_'): row['total'] for row in rows}

    return render(request, 'categoriesPage.html', {'counts': counts})

def search_products(request):
    q = request.GET.get('q', '').strip()[:100]
    pharmacy_id = request.GET.get('pharmacy', '')
    selected_pharmacy = None
    if pharmacy_id.isdecimal():
        selected_pharmacy = get_object_or_404(Pharmacy, pk=pharmacy_id)

    if q or selected_pharmacy:
        listings = buyable_listings().select_related('product__category', 'pharmacy')
        if selected_pharmacy:
            listings = listings.filter(pharmacy=selected_pharmacy)

        # Every word typed must match at least one of these fields
        for word in q.split():
            listings = listings.filter(
                Q(product__name__icontains=word)
                | Q(product__sub_category__icontains=word)
                | Q(product__category__name__icontains=word)
                | Q(pharmacy__name__icontains=word)
            )
        listings = listings.order_by('product__name', 'price', 'pk')
    else:
        listings = PharmacyProduct.objects.none()

    page_obj = Paginator(listings, 12).get_page(request.GET.get('page'))

    params = request.GET.copy()
    params.pop('page', None)

    customer = getattr(request.user, 'customer', None)
    wished_ids = set(customer.wishlist_items.values_list('product_id', flat=True)) if customer else set()

    for listing in page_obj:
        if customer and listing.pharmacy.offers_delivery:
            ok, km, _ = delivery_check(listing.pharmacy, customer)
            listing.delivery_status = 'in' if ok else ('out' if km is not None else '')
            listing.delivery_km = km

    return render(request, 'search_results.html', {
        'q': q,
        'selected_pharmacy': selected_pharmacy,
        'qs': params.urlencode(),
        'page_obj': page_obj,
        'wished_ids': wished_ids,
    })


def parse_price(value):
    try:
        price = Decimal(value)
    except (InvalidOperation, TypeError):
        return None
    return price if price.is_finite() and price >= 0 else None


def category_detail(request, category_slug):
    # A dictionary to map URL slugs to display titles
    category_titles = {
        'pain-relief': 'Pain Relief & Fever',
        'maternity-care': 'Baby and Maternity Care',
        'vitamins': 'Vitamins & Supplements',
        'first-aid': 'First Aid & Wound Care',
        'personal-care': 'Personal Care & Hygiene',
        'oral-care': 'Oral Care',
        'medical-equipment': 'Medical Equipment',
        'eye-ear-care': 'Eye and Ear Care',
        'sports-nutrition': 'Sports Nutrition and Fitness',
        'senior-care': 'Senior Care',
    }
    category_title = category_titles.get(category_slug, 'Category')

    # What customers can buy: available, in stock, from pharmacies with a valid license
    base = buyable_listings().filter(
        product__category__slug=category_slug,
    ).select_related('product', 'pharmacy')

    # Sidebar options come from the whole category, before any filtering
    sub_categories = (base.order_by('product__sub_category')
                        .values_list('product__sub_category', flat=True).distinct())
    pharmacies = Pharmacy.objects.filter(pk__in=base.values('pharmacy_id')).order_by('name')

    # Filters from the query string
    selected_sub = request.GET.get('sub', '').strip()
    selected_pharmacies = [int(i) for i in request.GET.getlist('pharmacy') if i.isdecimal()]
    min_price = parse_price(request.GET.get('min'))
    max_price = parse_price(request.GET.get('max'))
    if min_price is not None and max_price is not None and min_price > max_price:
        min_price, max_price = max_price, min_price
    sort = request.GET.get('sort', 'name')
    selected_delivery = request.GET.get('delivery', '')

    listings = base
    if selected_sub:
        listings = listings.filter(product__sub_category=selected_sub)
    if selected_pharmacies:
        listings = listings.filter(pharmacy_id__in=selected_pharmacies)
    if min_price is not None:
        listings = listings.filter(price__gte=min_price)
    if max_price is not None:
        listings = listings.filter(price__lte=max_price)
    if selected_delivery == 'yes':
        listings = listings.filter(pharmacy__offers_delivery=True)
    elif selected_delivery == 'no':
        listings = listings.filter(pharmacy__offers_delivery=False)

    sort_options = [
        ('name', 'Name (A–Z)'),
        ('price_asc', 'Price: Low to High'),
        ('price_desc', 'Price: High to Low'),
        ('rating', 'Top Rated'),
    ]
    order_by = {
        'name': 'product__name',
        'price_asc': 'price',
        'price_desc': '-price',
        'rating': '-product__rating',
    }
    listings = listings.order_by(order_by.get(sort, 'product__name'), 'pharmacy__name')

    page_obj = Paginator(listings, 12).get_page(request.GET.get('page'))

    params = request.GET.copy()
    params.pop('page', None)   # so page links keep the filters

    # Which products this customer already wishlisted (fills the hearts)
    customer = getattr(request.user, 'customer', None)
    wished_ids = set(customer.wishlist_items.values_list('product_id', flat=True)) if customer else set()

    for listing in page_obj:
        if customer and listing.pharmacy.offers_delivery:
            ok, km, _ = delivery_check(listing.pharmacy, customer)
            listing.delivery_status = 'in' if ok else ('out' if km is not None else '')
            listing.delivery_km = km

    return render(request, 'byCategory/category_detail.html', {
        'category_slug': category_slug,
        'category_title': category_title,
        'page_obj': page_obj,
        'sub_categories': sub_categories,
        'pharmacies': pharmacies,
        'selected_sub': selected_sub,
        'selected_pharmacies': selected_pharmacies,
        'min_value': request.GET.get('min', ''),
        'max_value': request.GET.get('max', ''),
        'sort': sort,
        'sort_options': sort_options,
        'qs': params.urlencode(),
        'wished_ids': wished_ids,
        'selected_delivery': selected_delivery,
        'filters_active': bool(selected_sub or selected_pharmacies or selected_delivery
                            or min_price is not None or max_price is not None),
    })


# ---------- Login / logout ----------

def login_view(request):
    next_url = request.POST.get('next') or request.GET.get('next', '')

    if request.method == 'POST':
        email = request.POST.get('email', '').strip().lower()
        user = authenticate(request, username=email, password=request.POST.get('password', ''))

        if user is not None:
            login(request, user)
            if not request.POST.get('remember'):
                request.session.set_expiry(0)  # expires when the browser closes
            if getattr(user, 'pharmacy', None):
                return redirect('dashboard_home')
            return redirect(safe_next(request, 'home'))

        return render(request, 'registration/login.html',
                        {'error': 'Incorrect email or password.', 'email': email, 'next': next_url})

    return render(request, 'registration/login.html', {'next': next_url})

def login_view(request):
    if request.method == 'POST':
        email = request.POST.get('email', '').strip().lower()
        user = authenticate(request, username=email, password=request.POST.get('password', ''))

        if user is not None:
            login(request, user)
            if not request.POST.get('remember'):
                request.session.set_expiry(0)  # expires when the browser closes
            if getattr(user, 'pharmacy', None):
                return redirect('dashboard_home')
            return redirect(safe_next(request, 'home'))

        return render(request, 'registration/login.html',
                    {'error': 'Incorrect email or password.', 'email': email})

    return render(request, 'registration/login.html')


def logout_view(request):
    if request.method == 'POST':  # Django expects logout via POST
        logout(request)
    return redirect('home')


# ---------- Customer registration ----------

def registerCustomer(request):
    if request.method == 'POST':
        p = request.POST
        email = p['email'].strip().lower()
        error = None

        if p['password'] != p['confirm_password']:
            error = 'Passwords do not match.'
        elif User.objects.filter(username=email).exists():
            error = 'An account with this email already exists.'
        else:
            try:
                validate_password(p['password'])
            except ValidationError as e:
                error = ' '.join(e.messages)

        if error:
            # send the typed values back so the form isn't wiped
            return render(request, 'registration/registerCustomer.html', {'error': error, 'data': p})

        with transaction.atomic():
            user = User.objects.create_user(
                username=email,
                email=email,
                password=p['password'],  # create_user hashes it
                first_name=p['fullname'].strip(),
            )
            Customer.objects.create(
                user=user,
                phone=p['phone'].strip(),
                address=p['address'].strip(),
            )

        login(request, user)
        return redirect('home')

    return render(request, 'registration/registerCustomer.html')


# ---------- Pharmacy registration (4 steps) ----------

def valid_upload(f):
    return (f.content_type in ALLOWED_TYPES
            and f.name.lower().endswith(ALLOWED_EXT)
            and f.size <= MAX_SIZE)


def save_upload(f):
    return default_storage.save(f'pharmacy_docs/{uuid.uuid4().hex}_{f.name}', f)


def step1(request):
    if request.method == 'POST':
        p = request.POST
        email = p['email'].strip().lower()
        error = None

        if p['password'] != p['confirm_password']:
            error = 'Passwords do not match.'
        elif User.objects.filter(username=email).exists():
            error = 'An account with this email already exists.'
        else:
            try:
                validate_password(p['password'])
            except ValidationError as e:
                error = ' '.join(e.messages)

        if error:
            return render(request, T + 'step1.html', {'error': error})

        request.session['reg'] = {
            'fullname': p['fullname'].strip(),
            'role': p['role'],
            'email': email,
            'phone': p['phone'].strip(),
            'password': make_password(p['password']),  # hashed, never the raw password
        }
        return redirect('step2')

    return render(request, T + 'step1.html')


def step2(request):
    reg = request.session.get('reg')
    if not reg or 'fullname' not in reg:
        return redirect('step1')

    if request.method == 'POST':
        p = request.POST
        reg.update({
            'pharmacy_name': p['pharmacy_name'].strip(),
            'pharmacy_type': p['pharmacy_type'],
            'tin': p['tin'].strip(),
            'street_address': p['street_address'].strip(),
            'location_pin': p['location_pin'].strip(),
        })
        request.session['reg'] = reg
        return redirect('step3')

    return render(request, T + 'step2.html')


def step3(request):
    reg = request.session.get('reg')
    if not reg or 'pharmacy_name' not in reg:
        return redirect('step2')

    if request.method == 'POST':
        error = None

        try:
            expiry = datetime.date.fromisoformat(request.POST['lto_expiry'])
            if expiry <= datetime.date.today():
                error = 'Your FDA LTO has expired. Please enter a valid expiration date.'
        except ValueError:
            error = 'Enter a valid expiration date.'

        files = {k: request.FILES.get(k) for k in ('lto_copy', 'prc_id', 'business_permit')}
        if not error and any(not f or not valid_upload(f) for f in files.values()):
            error = 'Upload all three documents as PDF, JPG, or PNG (max 5MB each).'

        if error:
            return render(request, T + 'step3.html', {'error': error})

        # Files can't live in the session, so save them now and keep only the paths
        for key, f in files.items():
            reg[key] = save_upload(f)

        reg['lto_number'] = request.POST['lto_number'].strip()
        reg['lto_expiry'] = expiry.isoformat()
        request.session['reg'] = reg
        return redirect('step4')

    return render(request, T + 'step3.html')


def step4(request):
    reg = request.session.get('reg')
    if not reg or 'lto_copy' not in reg:
        return redirect('step3')

    if request.method == 'POST':
        p = request.POST
        valid_providers = {
            'bank_transfer': {'BDO', 'BPI', 'Metrobank', 'UnionBank', 'Landbank'},
            'gcash': {'GCash'},
            'maya': {'Maya'},
        }
        proof = request.FILES.get('payout_proof')
        error = None

        if p.get('provider') not in valid_providers.get(p.get('settlement_method'), set()):
            error = 'Please choose a valid settlement method and provider.'
        elif not p.get('merchant_terms'):
            error = 'You must accept the Merchant Terms and Data Privacy Policy to continue.'
        elif proof and not valid_upload(proof):
            error = 'Proof must be a PDF, JPG, or PNG up to 5MB.'
        elif User.objects.filter(username=reg['email']).exists():
            error = 'An account with this email already exists.'

        if error:
            return render(request, T + 'step4.html', {'error': error})

        with transaction.atomic():
            user = User.objects.create(
                username=reg['email'],
                email=reg['email'],
                first_name=reg['fullname'],
                password=reg['password'],  # already hashed in step 1
            )
            Pharmacy.objects.create(
                owner=user,
                role=reg['role'],
                phone=reg['phone'],
                name=reg['pharmacy_name'],
                pharmacy_type=reg['pharmacy_type'],
                tin=reg['tin'],
                street_address=reg['street_address'],
                location_pin=reg['location_pin'],
                lto_number=reg['lto_number'],
                lto_expiry=reg['lto_expiry'],
                lto_copy=reg['lto_copy'],
                prc_id=reg['prc_id'],
                business_permit=reg['business_permit'],
                settlement_method=p['settlement_method'],
                provider=p['provider'],
                account_name=p['account_name'].strip(),
                account_number=p['account_number'].strip(),
                payout_proof=save_upload(proof) if proof else '',
                terms_agreed=True,
            )

        login(request, user)
        request.session.pop('reg', None)
        return redirect('dashboard_home')  

    return render(request, T + 'step4.html')

@login_required
def account_orders(request):
    customer = getattr(request.user, 'customer', None)
    if customer is None:          # e.g. a pharmacy owner
        return redirect('home')

    tabs = [(key, label) for key, label in Order.STATUS if key != 'cancelled']
    status = request.GET.get('status', 'to_pay_onsite')
    if status not in dict(tabs):
        status = 'to_pay_onsite'

    orders = (Order.objects
            .filter(customer=customer, status=status)
            .select_related('pharmacy', 'product'))

    return render(request, 'account/orders.html', {
        'active_page': 'orders',
        'tabs': tabs,
        'active_status': status,
        'orders': orders,
    })


@login_required
def cancel_order(request, order_id):
    customer = getattr(request.user, 'customer', None)
    if request.method == 'POST' and customer:
        order = get_object_or_404(Order, pk=order_id, customer=customer)  # only your own orders
        if order.status == 'to_pay_onsite':
            order.status = 'cancelled'
            order.save(update_fields=['status'])
    return redirect('account_orders')

# ---------- Helpers for customer-only pages ----------

def customer_required(view):
    """Must be logged in AND be a customer (pharmacy owners are sent home)."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        customer = getattr(request.user, 'customer', None)
        if customer is None:
            return redirect('home')
        request.customer = customer
        return view(request, *args, **kwargs)
    return login_required(wrapper)


def safe_next(request, default):
    """Where to go after a POST: the page the user came from, if it's on our site."""
    nxt = request.POST.get('next', '')
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        return nxt
    return default


def valid_image(f):
    if f.size > 2 * 1024 * 1024:  # 2 MB
        return False
    try:
        Image.open(f).verify()
        return True
    except Exception:
        return False
    finally:
        f.seek(0)


# ---------- My Profile ----------

@customer_required
def account_profile(request):
    customer = request.customer()
    pw_form = PasswordChangeForm(request.user)

    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'profile':
            fullname = request.POST.get('fullname', '').strip()[:150]
            phone = request.POST.get('phone', '').strip()[:20]
            address = request.POST.get('address', '').strip()[:255]
            picture = request.FILES.get('profile_picture')

            if not (fullname and phone and address):
                messages.error(request, 'Please fill in your name, phone, and address.')
            elif picture and not valid_image(picture):
                messages.error(request, 'Profile photo must be a JPG, PNG, or WebP image up to 2MB.')
            else:
                request.user.first_name = fullname
                request.user.save(update_fields=['first_name'])
                customer.phone = phone
                customer.address = address
                if picture:
                    customer.profile_picture = picture
                customer.save()
                messages.success(request, 'Profile updated.')
            return redirect('account_profile')

        if action == 'password':
            pw_form = PasswordChangeForm(request.user, request.POST)
            if pw_form.is_valid():
                user = pw_form.save()
                update_session_auth_hash(request, user)  # keeps the user logged in
                messages.success(request, 'Password changed.')
                return redirect('account_profile')
            # invalid: fall through and show the errors

    return render(request, 'account/profile.html', {
        'active_page': 'profile',
        'customer': customer,
        'pw_form': pw_form,
    })


# ---------- My Cart ----------

@customer_required
def account_cart(request):
    items = (CartItem.objects
                .filter(customer=request.customer)
                .select_related('product', 'listing__pharmacy'))
    total = sum(item.subtotal for item in items)

    return render(request, 'account/cart.html', {
        'active_page': 'cart',
        'items': items,
        'total': total,
    })


@customer_required
def cart_add(request, listing_id):
    if request.method == 'POST':
        listing = get_object_or_404(PharmacyProduct.objects.select_related('product', 'pharmacy'),
                                    pk=listing_id, is_available=True, stock__gt=0)
        item, created = CartItem.objects.get_or_create(
            customer=request.customer, listing=listing, defaults={'product': listing.product})
        if not created:
            item.quantity = min(item.quantity + 1, listing.stock, 99)
            item.save(update_fields=['quantity'])
        messages.success(request, f'{listing.product.name} from {listing.pharmacy.name} added to your cart.')
    return redirect(safe_next(request, 'account_cart'))


@customer_required
def cart_update(request, item_id):
    if request.method == 'POST':
        item = get_object_or_404(CartItem.objects.select_related('listing'),
                                pk=item_id, customer=request.customer)
        try:
            qty = int(request.POST.get('quantity', item.quantity))
        except ValueError:
            qty = item.quantity
        cap = min(item.listing.stock, 99) if item.listing_id else 99   # can't order more than the pharmacy has
        item.quantity = max(1, min(qty, cap))
        item.save(update_fields=['quantity'])
    return redirect('account_cart')


@customer_required
def cart_remove(request, item_id):
    if request.method == 'POST':
        item = get_object_or_404(CartItem, pk=item_id, customer=request.customer)
        item.delete()
        messages.success(request, 'Item removed from your cart.')
    return redirect('account_cart')


# ---------- Wishlists ----------

@customer_required
def account_wishlist(request):
    items = list(WishlistItem.objects.filter(customer=request.customer).select_related('product'))
    today = timezone.localdate()
    for item in items:
        # The cheapest pharmacy currently selling this product
        item.best = (PharmacyProduct.objects
                    .filter(product=item.product, is_available=True, stock__gt=0,
                            pharmacy__lto_expiry__gte=today)
                    .select_related('pharmacy').order_by('price').first())
    return render(request, 'account/wishlist.html', {
        'active_page': 'wishlist',
        'items': items,
    })


@customer_required
def wishlist_toggle(request, product_id):
    """Heart button: adds the product if it isn't wishlisted, removes it if it is."""
    if request.method == 'POST':
        product = get_object_or_404(Product, pk=product_id)
        item, created = WishlistItem.objects.get_or_create(customer=request.customer, product=product)
        if created:
            messages.success(request, f'{product.name} added to your wishlist.')
        else:
            item.delete()
            messages.success(request, f'{product.name} removed from your wishlist.')
    return redirect(safe_next(request, 'account_wishlist'))

# ---------- Pharmacy dashboard ----------

def pharmacy_required(view):
    """Must be logged in AND own a pharmacy (customers are sent home)."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        pharmacy = getattr(request.user, 'pharmacy', None)
        if pharmacy is None:
            return redirect('home')
        request.pharmacy = pharmacy
        return view(request, *args, **kwargs)
    return login_required(wrapper)


@pharmacy_required
def dashboard_home(request):
    pharmacy = request.pharmacy
    orders = Order.objects.filter(pharmacy=pharmacy)
    stock = PharmacyProduct.objects.filter(pharmacy=pharmacy)
    days_left = (pharmacy.lto_expiry - timezone.localdate()).days

    return render(request, 'dashboard/home.html', {
        'active_page': 'overview',
        'new_reservations': orders.filter(status='to_pay_onsite').count(),
        'total_orders': orders.count(),
        'products_listed': stock.count(),
        'low_stock_count': stock.filter(stock__lte=PharmacyProduct.LOW_STOCK).count(),
        'recent_orders': orders.select_related('product', 'customer__user')[:5],
        'lto_days_left': days_left,
        'lto_warning': days_left <= 30,
    })


@pharmacy_required
def dashboard_inventory(request):
    q = request.GET.get('q', '').strip()
    items = (PharmacyProduct.objects
            .filter(pharmacy=request.pharmacy)
            .select_related('product'))
    if q:
        items = items.filter(product__name__icontains=q)

    return render(request, 'dashboard/inventory.html', {
        'active_page': 'inventory',
        'items': items,
        'q': q,
    })


@pharmacy_required
def inventory_add(request):
    form = PharmacyProductForm(request.POST or None, pharmacy=request.pharmacy)

    if request.method == 'POST' and form.is_valid():
        item = form.save(commit=False)
        item.pharmacy = request.pharmacy
        item.save()
        messages.success(request, f'{item.product.name} added to your inventory.')
        return redirect('dashboard_inventory')

    return render(request, 'dashboard/inventory_form.html', {
        'active_page': 'inventory',
        'form': form,
        'editing': False,
    })


@pharmacy_required
def inventory_toggle(request, item_id):
    if request.method == 'POST':
        item = get_object_or_404(PharmacyProduct, pk=item_id, pharmacy=request.pharmacy)
        item.is_available = not item.is_available
        item.save(update_fields=['is_available'])
    return redirect('dashboard_inventory')


@pharmacy_required
def inventory_delete(request, item_id):
    if request.method == 'POST':
        item = get_object_or_404(PharmacyProduct, pk=item_id, pharmacy=request.pharmacy)
        name = item.product.name
        item.delete()
        messages.success(request, f'{name} removed from your inventory.')
    return redirect('dashboard_inventory')

# ---------- Pharmacy dashboard: orders, payouts, store profile ----------

# action: (statuses it is allowed from, status it moves the order to)
ORDER_ACTIONS = {
    'complete': ({'to_pay_onsite', 'to_receive'}, 'completed'),
    'ship': ({'to_deliver'}, 'to_receive'),
    'cancel': ({'to_pay_onsite', 'to_deliver'}, 'cancelled'),
}


def pharmacy_sales_total(pharmacy):
    """Sum of all completed orders for this pharmacy."""
    total = (Order.objects
            .filter(pharmacy=pharmacy, status='completed')
             .aggregate(t=Sum(F('unit_price') * F('quantity'),
                            output_field=DecimalField(max_digits=14, decimal_places=2)))['t'])
    return total or Decimal('0')


@pharmacy_required
def dashboard_orders(request):
    orders = Order.objects.filter(pharmacy=request.pharmacy)
    counts = dict(orders.order_by().values_list('status').annotate(n=Count('pk')))
    tabs = [(key, label, counts.get(key, 0)) for key, label in Order.STATUS]

    status = request.GET.get('status', 'to_pay_onsite')
    if status not in dict(Order.STATUS):
        status = 'to_pay_onsite'

    q = request.GET.get('q', '').strip()
    if q:   # searching looks through every status
        shown = orders.filter(order_number__icontains=q)
    else:
        shown = orders.filter(status=status)

    return render(request, 'dashboard/orders.html', {
        'active_page': 'orders',
        'tabs': tabs,
        'active_status': None if q else status,
        'orders': shown.select_related('product', 'customer__user'),
        'q': q,
    })


@pharmacy_required
def order_update(request, order_id):
    if request.method == 'POST':
        order = get_object_or_404(Order, pk=order_id, pharmacy=request.pharmacy)
        rule = ORDER_ACTIONS.get(request.POST.get('action'))

        if rule and order.status in rule[0]:
            order.status = rule[1]
            if order.status == 'completed':
                order.completed_at = timezone.now()
            order.save(update_fields=['status', 'completed_at'])
            if order.status == 'cancelled':
                restock(order)
            updates = {
                'to_receive': ('Out for delivery', 'is out for delivery.'),
                'completed': ('Order completed', 'has been completed.'),
                'cancelled': ('Order cancelled', 'was cancelled by the pharmacy.'),
            }
            if order.status in updates:
                title, text = updates[order.status]
                notify(order, title, f'Your order {order.order_number} {text}')
            messages.success(request, f'Order {order.order_number} updated: {order.get_status_display()}.')
        else:
            messages.error(request, 'That action is not available for this order.')

    return redirect(safe_next(request, 'dashboard_orders'))

@pharmacy_required
def order_detail(request, order_id):
    order = get_object_or_404(
        Order.objects.select_related('product', 'customer__user'),
        pk=order_id, pharmacy=request.pharmacy)

    return render(request, 'dashboard/order_detail.html', {
        'active_page': 'orders',
        'order': order,
    })

@pharmacy_required
def dashboard_payouts(request):
    pharmacy = request.pharmacy
    total_sales = pharmacy_sales_total(pharmacy)
    paid_out = pharmacy.payouts.filter(status='paid').aggregate(t=Sum('amount'))['t'] or Decimal('0')

    # The form edits a fresh copy, so an invalid attempt can't change what the page shows
    fresh = Pharmacy.objects.get(pk=pharmacy.pk)
    form = PayoutAccountForm(instance=fresh, user=request.user)

    if request.method == 'POST':
        form = PayoutAccountForm(request.POST, instance=fresh, user=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, 'Payout details updated.')
            return redirect('dashboard_payouts')

    return render(request, 'dashboard/payouts.html', {
        'active_page': 'payouts',
        'total_sales': total_sales,
        'paid_out': paid_out,
        'balance': total_sales - paid_out,
        'payouts': pharmacy.payouts.all()[:20],
        'form': form,
        'providers': SETTLEMENT_PROVIDERS,
    })


@pharmacy_required
def dashboard_store(request):
    pharmacy = request.pharmacy
    fresh = Pharmacy.objects.get(pk=pharmacy.pk)   # forms edit this copy, not the page's pharmacy
    initial = {'fullname': request.user.first_name}

    store_form = StoreProfileForm(instance=fresh, initial=initial)
    delivery_form = DeliverySettingsForm(instance=fresh)
    license_form = LicenseRenewalForm(
        pharmacy=pharmacy,
        initial={'lto_number': pharmacy.lto_number, 'lto_expiry': pharmacy.lto_expiry},
    )

    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'store':
            store_form = StoreProfileForm(request.POST, instance=fresh, initial=initial)
            if store_form.is_valid():
                store_form.save()
                request.user.first_name = store_form.cleaned_data['fullname']
                request.user.save(update_fields=['first_name'])
                messages.success(request, 'Store details updated.')
                return redirect('dashboard_store')

        elif action == 'delivery':
            delivery_form = DeliverySettingsForm(request.POST, instance=fresh)
            if delivery_form.is_valid():
                delivery_form.save()
                messages.success(request, 'Delivery settings updated.')
                return redirect('dashboard_store')

        elif action == 'license':
            license_form = LicenseRenewalForm(request.POST, request.FILES, pharmacy=pharmacy)
            if license_form.is_valid():
                data = license_form.cleaned_data
                pharmacy.lto_number = data['lto_number']
                pharmacy.lto_expiry = data['lto_expiry']
                new_copy = data.get('lto_copy')
                if new_copy:
                    pharmacy.lto_copy.save(f'{uuid.uuid4().hex}_{new_copy.name}', new_copy, save=False)
                pharmacy.save()
                messages.success(request, 'License details updated.')
                return redirect('dashboard_store')

    return render(request, 'dashboard/store.html', {
        'active_page': 'store',
        'pharmacy': pharmacy,
        'lto_days_left': (pharmacy.lto_expiry - timezone.localdate()).days,
        'store_form': store_form,
        'delivery_form': delivery_form,
        'license_form': license_form,
    })

@pharmacy_required
def product_new(request):
    form = NewProductForm(request.POST or None, request.FILES or None)

    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            listing = form.save(request.pharmacy)
        messages.success(request, f'{listing.product.name} was created and added to your inventory.')
        return redirect('dashboard_inventory')

    return render(request, 'dashboard/product_form.html', {
        'active_page': 'inventory',
        'form': form,
        'editing': False,
    })

@pharmacy_required
def inventory_edit(request, item_id):
    item = get_object_or_404(PharmacyProduct.objects.select_related('product'),
                                pk=item_id, pharmacy=request.pharmacy)

    form = PharmacyProductForm(request.POST or None, instance=item, pharmacy=request.pharmacy)

    # Product details can only be changed if this pharmacy created it and nobody else sells it
    details_form = None
    if item.can_edit_product:
        details_form = ProductDetailsForm(request.POST or None, request.FILES or None,
                                            instance=item.product, prefix='details')

    if request.method == 'POST':
        valid = form.is_valid()
        if details_form is not None:
            valid = details_form.is_valid() and valid   # check both so every error shows

        if valid:
            with transaction.atomic():
                form.save()
                if details_form is not None:
                    details_form.save()
            messages.success(request, f'{item.product.name} updated.')
            return redirect('dashboard_inventory')

    return render(request, 'dashboard/inventory_form.html', {
        'active_page': 'inventory',
        'form': form,
        'details_form': details_form,
        'editing': True,
        'item': item,
    })


@pharmacy_required
def product_edit(request, item_id):
    # Merged into the Edit page
    return redirect('inventory_edit', item_id=item_id)

# ---------- Address search + checkout ----------

@login_required
def geocode_view(request):
    """Used by the map pickers: turns an address into coordinates."""
    query = request.GET.get('q', '').strip()[:200]
    result = geocode(query) if query else None
    if not result:
        return JsonResponse({'found': False})
    lat, lon, label = result
    return JsonResponse({'found': True, 'lat': lat, 'lon': lon, 'label': label})


@customer_required
def checkout_location(request):
    """Saves the customer's delivery pin and address."""
    if request.method == 'POST':
        try:
            lat = Decimal(request.POST.get('latitude', '')).quantize(Decimal('0.000001'))
            lon = Decimal(request.POST.get('longitude', '')).quantize(Decimal('0.000001'))
        except InvalidOperation:
            messages.error(request, 'Drop a pin on the map first.')
            return redirect('checkout')

        address = request.POST.get('address', '').strip()[:255]
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or not address:
            messages.error(request, 'Enter your address and drop a pin on the map.')
        else:
            customer = request.customer
            customer.latitude, customer.longitude, customer.address = lat, lon, address
            customer.save(update_fields=['latitude', 'longitude', 'address'])
            messages.success(request, 'Delivery location saved.')
    return redirect('checkout')


class OutOfStock(Exception):
    pass


def place_orders(customer, groups, choices):
    """Creates the orders, reserves stock, and clears the cart. All or nothing."""
    with transaction.atomic():
        for group in groups:
            fulfillment = choices[group['pharmacy'].id]
            is_delivery = fulfillment == 'delivery'

            for item in group['items']:
                # Remove the cart line first, so a double click can't order it twice
                deleted, _ = CartItem.objects.filter(pk=item.pk, quantity=item.quantity).delete()
                # Deduct stock only if there is still enough
                reserved = PharmacyProduct.objects.filter(
                    pk=item.listing.pk, is_available=True, stock__gte=item.quantity
                ).update(stock=F('stock') - item.quantity)

                if not deleted or not reserved:
                    raise OutOfStock(item.product.name)

                order = Order.objects.create(
                    customer=customer, pharmacy=group['pharmacy'], product=item.product,
                    quantity=item.quantity, unit_price=item.unit_price,
                    fulfillment=fulfillment,
                    status='to_deliver' if is_delivery else 'to_pay_onsite',
                    delivery_address=customer.address if is_delivery else '',
                    delivery_distance_km=(Decimal(f"{group['distance']:.1f}")
                                            if is_delivery else None),
                )

                notify(order, 'Order placed',
                    f'Your order {order.order_number} for {item.product.name} '
                    f'from {group["pharmacy"].name} was placed.')


@customer_required
def checkout(request):
    customer = request.customer
    items = list(CartItem.objects.filter(customer=customer, listing__isnull=False)
                    .select_related('product', 'listing__pharmacy'))

    # One group per pharmacy, because each has its own delivery rules
    groups, problems = {}, []
    for item in items:
        listing = item.listing
        if not (listing.is_available and listing.stock >= item.quantity):
            problems.append(f'{item.product.name} ({listing.pharmacy.name}) is no longer available '
                            f'in that quantity. Please update your cart.')
        group = groups.setdefault(listing.pharmacy_id,
                                  {'pharmacy': listing.pharmacy, 'items': [], 'total': Decimal('0')})
        group['items'].append(item)
        group['total'] += item.subtotal

    groups = list(groups.values())
    for group in groups:
        ok, km, reason = delivery_check(group['pharmacy'], customer)
        group.update(can_deliver=ok, distance=km, reason=reason)

    total = sum((g['total'] for g in groups), Decimal('0'))

    if request.method == 'POST' and items and not problems:
        choices = {}
        for group in groups:
            pid = group['pharmacy'].id
            choice = request.POST.get(f'fulfillment_{pid}', 'pickup')
            if choice == 'delivery' and not group['can_deliver']:
                messages.error(request, f"{group['pharmacy'].name} can't deliver to your location. "
                                        f"Choose pickup or change your location.")
                return redirect('checkout')
            choices[pid] = 'delivery' if choice == 'delivery' else 'pickup'

        try:
            place_orders(customer, groups, choices)
        except OutOfStock as e:
            messages.error(request, f'We could not reserve {e}. Please check your cart and try again.')
            return redirect('account_cart')

        messages.success(request, 'Order placed! Your items are reserved.')
        tab = 'to_pay_onsite' if 'pickup' in choices.values() else 'to_deliver'
        return redirect(f"{reverse('account_orders')}?status={tab}")

    return render(request, 'account/checkout.html', {
        'active_page': 'cart',
        'customer': customer,
        'groups': groups,
        'problems': problems,
        'total': total,
        'has_items': bool(items),
    })


def restock(order):
    """Give a cancelled order's items back to the pharmacy's stock."""
    PharmacyProduct.objects.filter(pharmacy=order.pharmacy, product=order.product).update(
        stock=F('stock') + order.quantity)

@login_required
def cancel_order(request, order_id):
    customer = getattr(request.user, 'customer', None)
    if request.method == 'POST' and customer:
        order = get_object_or_404(Order, pk=order_id, customer=customer)
        with transaction.atomic():
            changed = Order.objects.filter(pk=order.pk, status='to_pay_onsite').update(status='cancelled')
            if changed:
                restock(order)
                notify(order, 'Order cancelled', f'You cancelled order {order.order_number}.')
        if changed:
            messages.success(request, 'Reservation cancelled.')
    return redirect('account_orders')

def find_pharmacy(request):
    pharmacies = (Pharmacy.objects
                    .filter(lto_expiry__gte=timezone.localdate(),
                            latitude__isnull=False, longitude__isnull=False)
                    .annotate(product_count=Count(
                        'stock', filter=Q(stock__is_available=True, stock__stock__gt=0)))
                    .order_by('name'))

    pharmacy_data = [{
        'name': p.name,
        'address': p.street_address,
        'phone': p.phone,
        'lat': float(p.latitude),
        'lon': float(p.longitude),
        'delivery': p.offers_delivery,
        'radius': float(p.delivery_radius_km),
        'count': p.product_count,
        'url': f"{reverse('search')}?pharmacy={p.id}",
    } for p in pharmacies]

    # A logged-in customer's saved pin is the backup if the browser can't share a location
    customer = getattr(request.user, 'customer', None)
    saved_location = None
    if customer and customer.latitude is not None and customer.longitude is not None:
        saved_location = [float(customer.latitude), float(customer.longitude)]

    return render(request, 'find_pharmacy.html', {
        'pharmacy_data': pharmacy_data,
        'saved_location': saved_location,
    })

# ---------- Notifications ----------

def notify(order, title, message):
    """Creates a notification for the customer who owns the order."""
    Notification.objects.create(
        customer=order.customer, order=order, title=title, message=message[:255])


@customer_required
def account_notifications(request):
    notifications = (Notification.objects
                    .filter(customer=request.customer)
                    .select_related('order'))
    page_obj = Paginator(notifications, 15).get_page(request.GET.get('page'))

    # Load the page first, so new ones are still highlighted on this visit
    page_obj.object_list = list(page_obj.object_list)
    unread_ids = [n.pk for n in page_obj.object_list if not n.is_read]
    Notification.objects.filter(pk__in=unread_ids).update(is_read=True)

    return render(request, 'account/notifications.html', {
        'active_page': 'notifications',
        'page_obj': page_obj,
    })

# ---------- About and Contact ----------

def about_page(request):
    return render(request, 'aboutPage.html')


def contact_page(request):
    initial = {}
    if request.user.is_authenticated:
        initial = {'name': request.user.first_name, 'email': request.user.email}

    form = ContactForm(request.POST or None, initial=initial)

    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Thank you! Your message has been received.')
        return redirect('contact')

    return render(request, 'contactPage.html', {'form': form})

@customer_required
def account_order_detail(request, order_id):
    order = get_object_or_404(
        Order.objects.select_related('product', 'pharmacy'),
        pk=order_id, customer=request.customer)

    return render(request, 'account/order_detail.html', {
        'active_page': 'orders',
        'order': order,
    })