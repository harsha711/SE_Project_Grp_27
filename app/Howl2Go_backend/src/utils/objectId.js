const OBJECT_ID_PATTERN = /^[0-9a-f]{24}$/i;

/**
 * Returns the id as a lowercase 24-character hex string, or null if it isn't one.
 *
 * Request input has to be a string here. mongoose.isValidObjectId also accepts numbers and
 * objects shaped like an ObjectId, which then fail when the query runs. Lowercasing makes the
 * id compare equal to stored ObjectIds, which always print in lowercase.
 */
export const parseObjectId = (value) =>
  typeof value === 'string' && OBJECT_ID_PATTERN.test(value) ? value.toLowerCase() : null;
