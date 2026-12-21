// Presentation only. The caller must receive a current protected own-group
// response; null never represents an empty roster. No I/O or client storage.
export function groupRoster(members, {query = "", filter = "all", language = "da"} = {}) {
    if (!Array.isArray(members)) return {status: "unavailable"};
    if (!["all", "overdue", "physical", "digital", "no-loans"].includes(filter)) {
        throw new RangeError("Unknown group roster filter");
    }

    const locale = language === "en" ? "en" : "da";
    const normalize = value => String(value).normalize("NFC").toLocaleLowerCase(locale);
    const needle = normalize(query).trim();
    const counts = {members: members.length, physical: 0, digital: 0, overdue: 0};
    const seenCards = new Set();
    const seenMembers = new Set();
    const rows = [];

    for (const member of members) {
        if (!Number.isSafeInteger(member?.row_ref) || member.row_ref < 1 || seenMembers.has(member.row_ref)
            || typeof member.display_name !== "string" || !Array.isArray(member.loans)) {
            return {status: "unavailable"};
        }
        seenMembers.add(member.row_ref);
        const loans = [];
        for (const loan of member.loans) {
            if (!Number.isSafeInteger(loan?.row_ref) || loan.row_ref < 1 || seenCards.has(loan.row_ref)
                || typeof loan.card_number !== "string"
                || !["digital", "physical"].includes(loan.loan_type)
                || !Number.isSafeInteger(loan.age_days) || loan.age_days < 0
                || typeof loan.overdue_boolean !== "boolean") {
                return {status: "unavailable"};
            }
            seenCards.add(loan.row_ref);
            counts[loan.loan_type]++;
            if (loan.overdue_boolean) counts.overdue++;
            loans.push({number: loan.card_number, type: loan.loan_type,
                ageDays: loan.age_days, overdue: loan.overdue_boolean});
        }

        const nameMatches = normalize(member.display_name).includes(needle);
        const visible = loans.filter(loan => (nameMatches || normalize(loan.number).includes(needle))
            && (filter === "all" || filter === loan.type || (filter === "overdue" && loan.overdue)));
        if (visible.length || (!loans.length && nameMatches && ["all", "no-loans"].includes(filter))) {
            rows.push({name: member.display_name, loans: visible});
        }
    }

    const collator = new Intl.Collator(locale, {numeric: true});
    rows.sort((a, b) => collator.compare(a.name, b.name));
    for (const row of rows) row.loans.sort((a, b) => collator.compare(a.number, b.number));
    return {status: !members.length ? "empty" : rows.length ? "ready" : "no-results", counts, rows};
}
