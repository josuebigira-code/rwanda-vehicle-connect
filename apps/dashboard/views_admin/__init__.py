"""View package: re-exports every view for URL routing."""
from .overview import admin_home
from .users import admin_users
from .users import admin_user_detail
from .users import admin_user_action
from .providers import admin_providers
from .providers import admin_provider_detail
from .providers import admin_provider_action
from .vehicles import admin_vehicles
from .vehicles import admin_vehicle_action
from .bookings import admin_rentals
from .bookings import admin_trips
from .bookings import admin_reservations
from .finance import admin_payments
from .finance import admin_payment_detail
from .finance import admin_payment_refund
from .finance import admin_refunds
from .finance import admin_refund_action
from .finance import admin_commissions
from .finance import admin_commission_action
from .finance import admin_settlement_create
from .finance import admin_settlements
from .finance import admin_settlement_detail
from .finance import admin_settlement_action
from .finance import admin_reconciliation
from .configuration import admin_settings
from .configuration import admin_setting_edit
from .configuration import admin_plans
from .configuration import admin_plan_edit
from .configuration import admin_categories
from .configuration import admin_category_edit
from .configuration import admin_locations
from .configuration import admin_support
from .configuration import admin_support_detail
from .configuration import admin_audit

__all__ = [
    "admin_home",
    "admin_users",
    "admin_user_detail",
    "admin_user_action",
    "admin_providers",
    "admin_provider_detail",
    "admin_provider_action",
    "admin_vehicles",
    "admin_vehicle_action",
    "admin_rentals",
    "admin_trips",
    "admin_reservations",
    "admin_payments",
    "admin_payment_detail",
    "admin_payment_refund",
    "admin_refunds",
    "admin_refund_action",
    "admin_commissions",
    "admin_commission_action",
    "admin_settlement_create",
    "admin_settlements",
    "admin_settlement_detail",
    "admin_settlement_action",
    "admin_reconciliation",
    "admin_settings",
    "admin_setting_edit",
    "admin_plans",
    "admin_plan_edit",
    "admin_categories",
    "admin_category_edit",
    "admin_locations",
    "admin_support",
    "admin_support_detail",
    "admin_audit",
]
