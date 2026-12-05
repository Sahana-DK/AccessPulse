/**
 * AccessPulse — Clearly Labelled Sample Demonstration Data
 * --------------------------------------------------------
 * All places, reports, timestamps, and user accounts below are FICTIONAL
 * sample data created solely for hackathon demonstration purposes.
 * Data resets on page reload (temporary frontend state).
 */

export const REPORT_CATEGORIES = [
  { id: 'LIFT_UNAVAILABLE', label: 'Lift / elevator unavailable', icon: '🛗' },
  { id: 'RAMP_BLOCKED', label: 'Wheelchair ramp blocked', icon: '♿' },
  { id: 'ENTRANCE_BLOCKED', label: 'Accessible entrance blocked or unavailable', icon: '🚪' },
  { id: 'FOOTPATH_OBSTRUCTED', label: 'Footpath or internal pathway obstructed', icon: '🚧' },
  { id: 'CROSSING_INACCESSIBLE', label: 'Inaccessible pedestrian crossing', icon: '🚸' },
  { id: 'TOILET_UNAVAILABLE', label: 'Accessible toilet unavailable or unusable', icon: '🚻' },
  { id: 'PARKING_BLOCKED', label: 'Accessible parking unavailable or blocked', icon: '🅿️' },
  { id: 'TEMPORARY_CONSTRUCTION', label: 'Temporary construction obstruction', icon: '🏗️' },
  { id: 'SIGNAGE_ISSUE', label: 'Signage / wayfinding / tactile paving issue', icon: '🪧' },
  { id: 'OTHER', label: 'Other accessibility issue', icon: 'ℹ️' }
];

export const PLACE_CATEGORIES = [
  'Metro station',
  'Hospital or clinic',
  'Library',
  'Railway station',
  'College or university',
  'Public park',
  'Shopping mall',
  'Government building'
];

// Demo accounts illustrating the single-account + per-place verified owner model
export const DEMO_USERS = [
  {
    id: 'user-visitor-1',
    name: 'Maya Lin',
    roleLabel: 'Community Visitor (No Owner Places)',
    email: 'maya.demo@accesspulse.example',
    ownedPlaceIds: []
  },
  {
    id: 'user-owner-1',
    name: 'Arjun Mehta',
    roleLabel: 'Verified Owner (MG Road Metro & Bowring Hospital)',
    email: 'arjun.demo@accesspulse.example',
    ownedPlaceIds: ['place-metro-mg', 'place-hospital-bowring']
  },
  {
    id: 'user-owner-2',
    name: 'Priya Nair',
    roleLabel: 'Verified Owner (State Central Library)',
    email: 'priya.demo@accesspulse.example',
    ownedPlaceIds: ['place-library-central']
  }
];

const now = Date.now();
const minsAgo = (m) => new Date(now - m * 60 * 1000).toISOString();
const hoursAgo = (h) => new Date(now - h * 60 * 60 * 1000).toISOString();

export const INITIAL_PLACES = [
  {
    id: 'place-metro-mg',
    name: 'MG Road Metro Station (Sample Demo)',
    address: 'Mahatma Gandhi Road, Ashok Nagar, Bengaluru',
    category: 'Metro station',
    lat: 12.9756,
    lng: 77.6066,
    isDemo: true,
    description: 'Elevated transit station with concourse lifts, tactile pathways, and street-level ramps.'
  },
  {
    id: 'place-hospital-bowring',
    name: 'Bowring & Lady Curzon Hospital (Sample Demo)',
    address: 'Lady Curzon Road, Shivaji Nagar, Bengaluru',
    category: 'Hospital or clinic',
    lat: 12.9822,
    lng: 77.6042,
    isDemo: true,
    description: 'Public hospital campus with outpatient ramps, accessible restrooms, and emergency bay.'
  },
  {
    id: 'place-library-central',
    name: 'State Central Library (Sample Demo)',
    address: 'Cubbon Park, Kasturba Road, Bengaluru',
    category: 'Library',
    lat: 12.9752,
    lng: 77.5906,
    isDemo: true,
    description: 'Historic heritage library inside Cubbon Park with side ramp and ground-floor reading hall.'
  },
  {
    id: 'place-railway-ksr',
    name: 'KSR Bengaluru Railway Station (Sample Demo)',
    address: 'Gubbi Thotadappa Road, Majestic, Bengaluru',
    category: 'Railway station',
    lat: 12.9781,
    lng: 77.5698,
    isDemo: true,
    description: 'Major rail hub with platform elevators, battery buggies, and ramp subways.'
  },
  {
    id: 'place-park-cubbon',
    name: 'Cubbon Park East Gate (Sample Demo)',
    address: 'Kasturba Road Entrance, Bengaluru',
    category: 'Public park',
    lat: 12.9763,
    lng: 77.5929,
    isDemo: true,
    description: 'Public green space with paved pedestrian walkways and accessible rest stops.'
  },
  {
    id: 'place-college-central',
    name: 'Central College Campus (Sample Demo)',
    address: 'Dr. Ambedkar Veedhi, Sampangi Rama Nagar, Bengaluru',
    category: 'College or university',
    lat: 12.9746,
    lng: 77.5855,
    isDemo: true,
    description: 'University campus with academic blocks, accessible auditorium entrance, and courtyard paths.'
  },
  {
    id: 'place-govt-vidhana',
    name: 'Vidhana Soudha West Gate (Sample Demo)',
    address: 'Ambedkar Veedhi, Bengaluru',
    category: 'Government building',
    lat: 12.9797,
    lng: 77.5912,
    isDemo: true,
    description: 'Public civic complex with visitor gate ramps and accessible reception lobby.'
  },
  {
    id: 'place-mall-orion',
    name: 'Orion Mall West Entrance (Sample Demo)',
    address: 'Dr. Rajkumar Road, Rajajinagar, Bengaluru',
    category: 'Shopping mall',
    lat: 13.0110,
    lng: 77.5550,
    isDemo: true,
    description: 'Multi-level retail center with accessible basement parking, lifts, and family restrooms.'
  }
];

export const INITIAL_REPORTS = [
  {
    id: 'rep-101',
    placeId: 'place-metro-mg',
    reporterId: 'user-visitor-1',
    reporterAlias: 'Community Contributor #14',
    category: 'LIFT_UNAVAILABLE',
    title: 'Exit B street-to-concourse lift out of service',
    description: 'The elevator near Exit B has an "Out of Order — Technician Notified" sign and barriers placed in front of the doors. Escalator and stairs remain open.',
    status: 'CONFIRMED_ACTIVE',
    verificationState: 'COMMUNITY_CONFIRMED',
    confirmations: ['user-visitor-1', 'user-demo-2', 'user-demo-3'],
    disputes: [],
    createdAt: hoursAgo(2.5),
    lastConfirmedAt: minsAgo(28),
    lastUpdatedAt: minsAgo(28),
    resolvedAt: null,
    ownerResponse: {
      authorName: 'Arjun Mehta (Station Accessibility Lead)',
      text: 'Maintenance crew is on-site inspecting the hydraulic relay. Exit A lift remains operational in the meantime.',
      updatedAt: minsAgo(20),
      handlingStage: 'Investigating'
    },
    history: [
      { time: hoursAgo(2.5), actor: 'Community Contributor #14', action: 'Submitted report', note: 'Initial observation logged.' },
      { time: hoursAgo(1.2), actor: 'Independent Visitor #09', action: 'Confirmed still present', note: 'Verified lift doors locked.' },
      { time: minsAgo(28), actor: 'Independent Visitor #22', action: 'Confirmed still present', note: 'Still out of service at 12:10.' },
      { time: minsAgo(20), actor: 'Arjun Mehta (Verified Owner)', action: 'Owner acknowledged & responded', note: 'Marked status as Investigating.' }
    ]
  },
  {
    id: 'rep-102',
    placeId: 'place-metro-mg',
    reporterId: 'user-demo-4',
    reporterAlias: 'Community Contributor #08',
    category: 'TOILET_UNAVAILABLE',
    title: 'Platform 2 accessible restroom lock repaired',
    description: 'Latch was jammed earlier this week; accessible toilet door now opens cleanly and alarm pull-cord is unobstructed.',
    status: 'RESOLVED',
    verificationState: 'COMMUNITY_CONFIRMED',
    confirmations: ['user-demo-4', 'user-visitor-1'],
    disputes: [],
    createdAt: hoursAgo(26),
    lastConfirmedAt: hoursAgo(4),
    lastUpdatedAt: hoursAgo(4),
    resolvedAt: hoursAgo(4),
    ownerResponse: {
      authorName: 'Arjun Mehta (Station Accessibility Lead)',
      text: 'Lock mechanism replaced and tested.',
      updatedAt: hoursAgo(5),
      handlingStage: 'Resolved'
    },
    history: [
      { time: hoursAgo(26), actor: 'Community Contributor #08', action: 'Submitted report', note: 'Door latch jammed.' },
      { time: hoursAgo(5), actor: 'Arjun Mehta (Verified Owner)', action: 'Submitted resolution', note: 'Hardware replaced.' },
      { time: hoursAgo(4), actor: 'Community Contributor #14', action: 'Confirmed resolved', note: 'Verified usable.' }
    ]
  },
  {
    id: 'rep-103',
    placeId: 'place-hospital-bowring',
    reporterId: 'user-owner-2',
    reporterAlias: 'Community Contributor #19',
    category: 'RAMP_BLOCKED',
    title: 'OPD Wing B wheelchair ramp blocked by parked delivery vans',
    description: 'Two supply vans parked directly across the lower landing of the OPD entrance ramp, leaving no clearance for wheelchairs.',
    status: 'NEW_UNVERIFIED',
    verificationState: 'AWAITING_CONFIRMATION',
    confirmations: ['user-owner-2'],
    disputes: [],
    createdAt: minsAgo(35),
    lastConfirmedAt: minsAgo(35),
    lastUpdatedAt: minsAgo(35),
    resolvedAt: null,
    ownerResponse: null,
    history: [
      { time: minsAgo(35), actor: 'Community Contributor #19', action: 'Submitted report', note: 'Awaiting independent confirmation.' }
    ]
  },
  {
    id: 'rep-104',
    placeId: 'place-library-central',
    reporterId: 'user-visitor-1',
    reporterAlias: 'Community Contributor #14',
    category: 'FOOTPATH_OBSTRUCTED',
    title: 'Side garden pathway blocked by fallen branch & cones',
    description: 'Pathway leading to the step-free side entrance had maintenance cones placed around a fallen branch.',
    status: 'NEEDS_RECONFIRMATION',
    verificationState: 'AWAITING_CONFIRMATION',
    confirmations: ['user-visitor-1'],
    disputes: [],
    createdAt: hoursAgo(11),
    lastConfirmedAt: hoursAgo(11),
    lastUpdatedAt: hoursAgo(11),
    resolvedAt: null,
    ownerResponse: null,
    history: [
      { time: hoursAgo(11), actor: 'Community Contributor #14', action: 'Submitted report', note: 'Pathway narrowed by cones.' }
    ]
  },
  {
    id: 'rep-105',
    placeId: 'place-railway-ksr',
    reporterId: 'user-demo-5',
    reporterAlias: 'Community Contributor #31',
    category: 'ENTRANCE_BLOCKED',
    title: 'Platform 1–4 foot-overbridge ramp gated for cable trenching',
    description: 'Metal barricades block the main ramp approach near Gate 2 while utility trenching is underway. No clear step-free detour sign posted.',
    status: 'CONFIRMED_ACTIVE',
    verificationState: 'COMMUNITY_CONFIRMED',
    confirmations: ['user-demo-5', 'user-demo-6'],
    disputes: [],
    createdAt: hoursAgo(3),
    lastConfirmedAt: minsAgo(45),
    lastUpdatedAt: minsAgo(45),
    resolvedAt: null,
    ownerResponse: null,
    history: [
      { time: hoursAgo(3), actor: 'Community Contributor #31', action: 'Submitted report', note: 'Barricades across ramp.' },
      { time: minsAgo(45), actor: 'Independent Visitor #12', action: 'Confirmed still present', note: 'Work still ongoing.' }
    ]
  },
  {
    id: 'rep-106',
    placeId: 'place-college-central',
    reporterId: 'user-demo-7',
    reporterAlias: 'Community Contributor #42',
    category: 'CROSSING_INACCESSIBLE',
    title: 'North gate curb cut flooded after morning watering',
    description: 'One visitor noted standing water at the tactile crossing; another visitor reported it had drained by mid-morning.',
    status: 'DISPUTED',
    verificationState: 'DISPUTED',
    confirmations: ['user-demo-7'],
    disputes: ['user-demo-8'],
    createdAt: hoursAgo(4),
    lastConfirmedAt: hoursAgo(1.5),
    lastUpdatedAt: hoursAgo(1.5),
    resolvedAt: null,
    ownerResponse: null,
    history: [
      { time: hoursAgo(4), actor: 'Community Contributor #42', action: 'Submitted report', note: 'Water pooling at curb cut.' },
      { time: hoursAgo(1.5), actor: 'Independent Visitor #05', action: 'Disputed / conflicting observation', note: 'Crossing appeared passable when checked.' }
    ]
  },
  {
    id: 'rep-107',
    placeId: 'place-park-cubbon',
    reporterId: 'user-demo-3',
    reporterAlias: 'Community Contributor #03',
    category: 'TEMPORARY_CONSTRUCTION',
    title: 'Weekend festival stage cleared from East Gate apron',
    description: 'Temporary event fencing was dismantled; paved entrance path is clear again.',
    status: 'RESOLVED',
    verificationState: 'COMMUNITY_CONFIRMED',
    confirmations: ['user-demo-3', 'user-visitor-1'],
    disputes: [],
    createdAt: hoursAgo(30),
    lastConfirmedAt: hoursAgo(6),
    lastUpdatedAt: hoursAgo(6),
    resolvedAt: hoursAgo(6),
    ownerResponse: null,
    history: [
      { time: hoursAgo(30), actor: 'Community Contributor #03', action: 'Submitted report', note: 'Event fencing blocking apron.' },
      { time: hoursAgo(6), actor: 'Community Contributor #14', action: 'Marked resolved', note: 'Fencing removed.' }
    ]
  }
];
