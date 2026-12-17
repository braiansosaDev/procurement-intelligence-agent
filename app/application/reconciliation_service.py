"""Gathers ERP data for an invoice and runs the deterministic reconciliation engine."""

from app.domain.errors import AmbiguousInvoiceReferenceError, InvoiceNotFoundError
from app.domain.reconciliation import ReconciliationResult, reconcile
from app.infrastructure.db.erp_repository import SqlErpRepository


class ReconciliationService:
    def __init__(self, erp: SqlErpRepository) -> None:
        self._erp = erp

    async def reconcile_invoice(self, reference: str) -> ReconciliationResult:
        invoices = await self._erp.find_invoices_by_reference(reference)
        if not invoices:
            raise InvoiceNotFoundError(reference)
        if len(invoices) > 1:
            raise AmbiguousInvoiceReferenceError(reference, tuple(i.number for i in invoices))
        invoice = invoices[0]

        supplier = await self._erp.get_supplier(invoice.supplier_id)
        if supplier is None:
            raise LookupError(f"La factura {invoice.number} referencia un proveedor inexistente.")

        purchase_order = None
        receipts = []
        if invoice.purchase_order_id is not None:
            purchase_order = await self._erp.get_purchase_order(invoice.purchase_order_id)
            if purchase_order is None:
                raise LookupError(f"La factura {invoice.number} referencia una OC inexistente.")
            receipts = await self._erp.get_receipts_for_order(purchase_order.id)

        return reconcile(
            invoice,
            supplier=supplier,
            purchase_order=purchase_order,
            receipts=receipts,
            supplier_invoices=await self._erp.list_supplier_invoices(supplier.id),
        )
