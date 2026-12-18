const COLUMNS = 'ABCDEF';

/** Cell name on the 5x6 board, for example "B3". */
export const cellCoord = (idx: number) => `${COLUMNS[idx % 6]}${Math.floor(idx / 6) + 1}`;
