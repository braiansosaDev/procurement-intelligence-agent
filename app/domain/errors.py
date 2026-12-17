"""Domain errors. Messages are user-facing and in Spanish."""


class DomainError(Exception):
    """Base class for expected, user-reportable domain errors."""


class InvoiceNotFoundError(DomainError):
    def __init__(self, reference: str) -> None:
        self.reference = reference
        super().__init__(f"No se encontró ninguna factura para la referencia '{reference}'.")


class AmbiguousInvoiceReferenceError(DomainError):
    def __init__(self, reference: str, candidates: tuple[str, ...]) -> None:
        self.reference = reference
        self.candidates = candidates
        super().__init__(
            f"La referencia '{reference}' coincide con varias facturas: "
            f"{', '.join(candidates)}. Indicá el número exacto."
        )


class ResourceNotFoundError(DomainError):
    def __init__(self, resource: str, reference: str) -> None:
        self.resource = resource
        self.reference = reference
        super().__init__(f"No se encontró {resource} '{reference}'.")
