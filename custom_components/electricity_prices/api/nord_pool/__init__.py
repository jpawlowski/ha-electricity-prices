"""
Day-ahead prices from the data portal of Nord Pool, without a login.

The terms of the website do not permit automatic extraction, which the setup says and the user has to confirm. The source
is complete in this folder: removing it takes this folder, its line in `PROVIDERS` and its texts.
"""

from .provider import ElectricityPricesNordPoolProvider

__all__ = ["ElectricityPricesNordPoolProvider"]
