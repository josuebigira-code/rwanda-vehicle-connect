"""View package: re-exports every view for URL routing."""
from .overview import provider_home
from .overview import provider_analytics
from .vehicles import provider_vehicles
from .vehicles import provider_vehicle_create
from .vehicles import provider_vehicle_edit
from .vehicles import provider_vehicle_images
from .vehicles import provider_image_action
from .vehicles import provider_vehicle_documents
from .vehicles import provider_document_delete
from .vehicles import provider_vehicle_availability
from .vehicles import provider_block_delete
from .vehicles import provider_vehicle_archive
from .trips import provider_trips
from .trips import provider_trip_create
from .trips import provider_trip_edit
from .trips import provider_recurring_create
from .trips import provider_recurring_generate
from .drivers import provider_drivers
from .drivers import provider_driver_edit
from .drivers import provider_driver_delete
from .bookings import provider_bookings
from .bookings import provider_reservations
from .bookings import provider_reviews
from .account import provider_finance
from .account import provider_subscription
from .account import provider_verification
from .account import provider_insurance
from .files import provider_credential_file
from .files import provider_vehicle_document_file

__all__ = [
    "provider_home",
    "provider_analytics",
    "provider_vehicles",
    "provider_vehicle_create",
    "provider_vehicle_edit",
    "provider_vehicle_images",
    "provider_image_action",
    "provider_vehicle_documents",
    "provider_document_delete",
    "provider_vehicle_availability",
    "provider_block_delete",
    "provider_vehicle_archive",
    "provider_trips",
    "provider_trip_create",
    "provider_trip_edit",
    "provider_recurring_create",
    "provider_recurring_generate",
    "provider_drivers",
    "provider_driver_edit",
    "provider_driver_delete",
    "provider_bookings",
    "provider_reservations",
    "provider_reviews",
    "provider_finance",
    "provider_subscription",
    "provider_verification",
    "provider_insurance",
    "provider_credential_file",
    "provider_vehicle_document_file",
]
