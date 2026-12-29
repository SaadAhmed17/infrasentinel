// Project, team and contact details for the public pages (home, about, contact).
// Edit them here; every page reads them from this one place.

export const PROJECT = {
  name: 'InfraSentinel',
  degree: 'BS Computer Science',
  department: 'Department of Computer Science',
  university: 'Air University Islamabad',
};

export const TEAM = [
  { name: 'Saad Ahmed', role: 'Team Lead, AI & Backend' },
  { name: 'Hashim Ahmed Khan', role: 'Developer' },
  { name: 'Farhan Ali', role: 'Frontend' },
];

export const SUPERVISOR = 'Ms. Quratulain Zahid';

export const CONTACT = {
  email: 'xaadahmed17@gmail.com',
  github: 'https://github.com/SaadAhmed17',
  linkedin: 'https://www.linkedin.com/in/saad~ahmed/',
};

/** "Hashim Ahmed Khan" -> "HA" */
export function initials(name: string) {
  return name
    .split(' ')
    .map((w) => w.charAt(0))
    .slice(0, 2)
    .join('');
}
