"""
Day-ahead prices from the data portal of Nord Pool, without a login.

The terms of the website do not permit automatic extraction, which the setup says and the user has to confirm. The service
is complete in this folder: removing it takes this folder, its line in `exchange/provider.py` and its texts.
"""

from .service import ElectricityPricesNordPoolService

__all__ = ["ElectricityPricesNordPoolService"]
