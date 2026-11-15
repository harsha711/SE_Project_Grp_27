const DIGITS = /^\d+$/;

/**
 * Returns the value as a whole number, or NaN if it isn't one.
 *
 * Accepts a JSON integer or a string of digits. parseInt reads only the leading digits, so it
 * turned '1.5' into 1, '2abc' into 2, [2] into 2 and 1e21 into 1 instead of rejecting them.
 * Range checks are left to the caller.
 */
export const parseWholeNumber = (value) => {
  let number = NaN;

  if (typeof value === 'number') {
    number = value;
  } else if (typeof value === 'string' && DIGITS.test(value)) {
    number = Number(value);
  }

  return Number.isSafeInteger(number) ? number : NaN;
};
