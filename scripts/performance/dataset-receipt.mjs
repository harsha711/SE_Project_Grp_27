/* global db */
// Evaluated by the MongoDB shell, not by Node. Read only identifiers and counts.
JSON.stringify({
  users: db.users.find({ role: 'user' }, { _id: 1 }).sort({ _id: 1 }).map(x => x._id.valueOf()),
  total: db.users.countDocuments({}),
  menu: db.fastfooditems.find({}, { _id: 1 }).sort({ _id: 1 }).map(x => x._id.toString()),
  carts: db.carts.find({}, { items: 1 }).map(x => x.items.length),
});
