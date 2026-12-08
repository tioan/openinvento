"""Preprinted label sheets: reserve label codes for an inventory, print them, assign them later."""
RESERVE_MIN = 1
RESERVE_MAX = 500


def generate_reserved_codes_pdf(codes, grouping, size, layout, code_type, error_correction, use_urls):
    raise NotImplementedError


def labels_with_codes(codes) -> bool:
    raise NotImplementedError


def reserve_labels(inventory, count, render):
    raise NotImplementedError


def assign_reserved_label(reservation, entry):
    raise NotImplementedError
