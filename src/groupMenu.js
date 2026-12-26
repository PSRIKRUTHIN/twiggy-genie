export function filterMenu(dishes, query, category, compatible, sort) {
  const rows = dishes.filter(d => d.name.toLowerCase().includes(query.trim().toLowerCase())
    && (!compatible || d.safety_compatible)
    && (!category || (category === 'jain' ? d.jain_friendly && d.veg_type === 'veg' : d.veg_type === category)));
  return rows.sort((a,b) => sort === 'low' ? a.price-b.price : sort === 'high' ? b.price-a.price : b.rating-a.rating);
}

export function venueLabel(r) {
  const status = r.is_open ? (r.eta ? 'Fastest ' + r.eta + ' min' : 'Open') : 'Closed';
  return [r.name, r.cuisine, r.city, '★ '+r.rating, status].join(' · ');
}
