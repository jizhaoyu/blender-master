"""Custom exceptions for the Human Reconstruction System (HRS)."""

from __future__ import annotations


class HRSError(Exception):
    """Base exception for all HRS errors."""


class LicenseGateError(HRSError, PermissionError):
    """Raised when a model lacks license acceptance, local weights, or triggers a blocked download."""


class ReferenceTypeError(HRSError, ValueError):
    """Raised when an invalid or disallowed reference asset type is used for reconstruction."""


class HRSValidationError(HRSError, ValueError):
    """Raised when inputs, parameters, or quality/validation checks fail invariants."""


class PipelineCheckpointError(HRSError, RuntimeError):
    """Raised when saving, loading, or resuming a pipeline checkpoint fails."""
