// The publisher's details, written once for every legal page (C05 to C09). The foundation has no
// publisher: every value is an explicit placeholder, never a plausible fake entity. A project
// replaces them here before it goes live (`isPlaceholder` finds the ones left).
export const PLACEHOLDER_PREFIX = "TO FILL: ";

export type Publisher = {
  name: string;
  legalForm: string;
  shareCapital: string;
  address: string;
  registration: string;
  vatNumber: string;
  contact: string;
  director: string;
  hostName: string;
  hostAddress: string;
  hostPhone: string;
};

export const publisher: Publisher = {
  name: `${PLACEHOLDER_PREFIX}publisher name`,
  legalForm: `${PLACEHOLDER_PREFIX}legal form`,
  shareCapital: `${PLACEHOLDER_PREFIX}share capital`,
  address: `${PLACEHOLDER_PREFIX}registered office`,
  registration: `${PLACEHOLDER_PREFIX}SIREN or RCS number`,
  vatNumber: `${PLACEHOLDER_PREFIX}VAT number`,
  contact: `${PLACEHOLDER_PREFIX}contact email or phone`,
  director: `${PLACEHOLDER_PREFIX}publication director`,
  hostName: `${PLACEHOLDER_PREFIX}host name`,
  hostAddress: `${PLACEHOLDER_PREFIX}host address`,
  hostPhone: `${PLACEHOLDER_PREFIX}host phone number`,
};

export function placeholders(details: Publisher): string[] {
  return Object.values(details).filter((value) => value.startsWith(PLACEHOLDER_PREFIX));
}
