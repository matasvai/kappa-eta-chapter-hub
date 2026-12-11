// The Hub reads only dates. All academic records and review remain in Scholarship.
export function hubScholarship(checkpoints, today, role) {
  const href = role === 'chair' ? '#queue' : '#overview';
  const next = checkpoints.find(checkpoint => checkpoint.date >= today);
  const sevenDaysAgo = new Date(Date.parse(today) - 7 * 86400000).toISOString().slice(0, 10);
  const recent = checkpoints.findLast(checkpoint => checkpoint.date >= sevenDaysAgo && checkpoint.date < today);
  return {
    scholarship: {
      href,
      deadline: next ? { date: next.date, title: 'Scholarship checkpoint', href } : null,
    },
    changes: recent ? [{ date: recent.date, title: 'Scholarship checkpoint passed', href }] : [],
  };
}
