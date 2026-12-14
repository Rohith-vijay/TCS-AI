"""Import every model so SQLAlchemy metadata (and Alembic autogenerate) sees all tables."""
from app.analytics.models import Forecast, ModelRun
from app.auth.models import User, UserStore
from app.campaigns.models import Campaign, CampaignApproval, CampaignItem, PolicyConfig, Recommendation
from app.common.models import AuditLog, ImportJob, ImportRejectedRow, Job, Notification
from app.customers.models import Customer, Segment, SegmentMembership, SegmentStorePresence
from app.inventory.models import Inventory, StockMovement
from app.organizations.models import Organization, Region, Store
from app.products.models import Category, Product
from app.sales.models import Sale, SaleItem, SalesDaily

ALL_MODELS = [
    Organization, User, Region, Store, UserStore, Category, Product, Inventory, StockMovement,
    Customer, Sale, SaleItem, Segment, SegmentMembership, Forecast, Recommendation, Campaign,
    CampaignItem, CampaignApproval, PolicyConfig, ImportJob, AuditLog, Notification, ModelRun,
    SalesDaily, SegmentStorePresence, ImportRejectedRow, Job,
]
