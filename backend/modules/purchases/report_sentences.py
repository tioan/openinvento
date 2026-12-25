"""What the insurance report says around its articles, the same in the PDF and the CSV file."""


def heading(report, texts):
    """What the report is about, in sentences."""
    options = report.options
    lines = [texts("as_of", date=texts.day(report.day))]
    if options.area is not None:
        lines.append(texts("in_area", area=options.area.name))
    lines += [texts("entered_by_hand"), f"{texts(options.kind)}: {texts(f'{options.kind}_hint')}"]
    if options.lowest:
        lines.append(texts("lowest_hint", amount=texts.number(options.lowest)))
    return lines


def total(sums, texts):
    if not sums.amounts:
        return texts("unknown")
    amount = texts.sums(sums.amounts)
    return texts("at_least", amount=amount) if sums.at_least else amount


def closing(report, texts):
    """What is missing in the total, and what was left out."""
    lines = [texts.counted(f"sum_{note}", count) for note, count in report.notes()]
    left_out = report.left_out
    if left_out.articles:
        lines.append(texts.counted("left_out", left_out.articles, amount=texts.sums(left_out.amounts)))
    if report.left_out_unknown:
        lines.append(texts.counted("left_out_unknown", report.left_out_unknown))
    return lines


def disposals_heading(report, texts):
    """What the list of the disposals is about, without its title."""
    lines = [texts("disposals_hint")]
    if report.options.lowest:
        lines.append(texts("disposals_lowest"))
    return lines


def disposals_title(report, texts):
    first, last = report.options.period
    return texts("disposals", first=texts.day(first), last=texts.day(last))


def disposals_closing(report, texts):
    """The sums of the disposals, and what is missing in them."""
    if not report.disposals:
        return [texts("disposals_nothing")]
    received = report.received.amounts
    lines = [
        texts("disposals_total", amount=total(report.disposed, texts)),
        texts("received_total", amount=texts.sums(received)) if received else texts("received_nothing"),
    ]
    unknown = sum(not row.amounts for row in report.disposals)
    incomplete = sum(bool(row.amounts and row.notes) for row in report.disposals)
    if unknown:
        lines.append(texts.counted("disposals_unknown", unknown))
    if incomplete:
        lines.append(texts.counted("disposals_incomplete", incomplete))
    return lines


def disposals_summary(report, texts):
    """The same as summary() for the file with the disposals."""
    options = report.options
    lines = [disposals_title(report, texts), f"{texts('title')}: {report.inventory}", texts("as_of", date=texts.day(report.day))]
    if options.area is not None:
        lines.append(texts("in_area", area=options.area.name))
    return [*lines, texts("entered_by_hand"), texts(options.kind), *disposals_heading(report, texts), *disposals_closing(report, texts)]


def summary(report, texts):
    lines = [f"{texts('title')}: {report.inventory}", *heading(report, texts)]
    if report.sums.articles:
        articles = texts.counted("articles", report.sums.articles)
        lines.append(f"{texts('total')}: {total(report.sums, texts)} ({articles})")
    else:
        lines.append(texts("nothing"))
    return [*lines, *closing(report, texts)]
