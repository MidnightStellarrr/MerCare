import hashlib
import time
from math import asin, cos, radians, sin, sqrt

import requests
from django.core.cache import cache


# ---------- Distance and delivery range ----------

def distance_km(lat1, lon1, lat2, lon2):
    """Straight-line distance between two points."""
    lat1, lon1, lat2, lon2 = map(radians, (lat1, lon1, lat2, lon2))
    a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * asin(sqrt(a))


def delivery_check(pharmacy, customer):
    """Returns (can_deliver, distance_km_or_None, reason_if_not)."""
    if not pharmacy.offers_delivery:
        return False, None, 'This pharmacy does not offer delivery.'
    if pharmacy.latitude is None or pharmacy.longitude is None:
        return False, None, 'This pharmacy has not set its location yet.'
    if customer.latitude is None or customer.longitude is None:
        return False, None, 'Set your delivery location above to see if delivery is available.'

    km = distance_km(float(customer.latitude), float(customer.longitude),
                        float(pharmacy.latitude), float(pharmacy.longitude))
    if km > float(pharmacy.delivery_radius_km):
        return False, km, (f'You are {km:.1f} km away. This pharmacy delivers '
                            f'within {pharmacy.delivery_radius_km:g} km.')
    return True, km, ''


# ---------- Nominatim (address search) ----------

def geocode(query):
    """Look up an address. Returns (lat, lon, label) or None."""
    key = 'geocode:' + hashlib.sha1(query.lower().encode()).hexdigest()
    cached = cache.get(key)
    if cached is not None:
        return cached or None          # () means "no result"

    # Wait so requests are at least 1 second apart
    while not cache.add('nominatim_lock', True, 1):
        time.sleep(0.2)

    try:
        response = requests.get(
            'https://nominatim.openstreetmap.org/search',
            params={'q': query, 'format': 'jsonv2', 'limit': 1, 'countrycodes': 'ph'},
            headers={'User-Agent': 'MerCare-school-project/1.0 (your-email@example.com)'},
            timeout=8,
        )
        response.raise_for_status()
        results = response.json()
    except (requests.RequestException, ValueError):
        return None

    result = ((float(results[0]['lat']), float(results[0]['lon']), results[0]['display_name'])
                if results else None)
    cache.set(key, result or (), 60 * 60 * 24)
    return result