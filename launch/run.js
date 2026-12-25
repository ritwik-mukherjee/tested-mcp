window.RUN = {
 "prompt": "Renew my licence with the standard service. Book the earliest Saturday that has room. I accept the declaration.",
 "credit": "Real run: Claude Opus 5.6 on the generated server. 8 tool calls, 3 cents",
 "calls": [
  {
   "tool": "get_portal_licences",
   "note": "Licence expires 15 January"
  },
  {
   "tool": "get_portal_notices",
   "note": "3 notices read"
  },
  {
   "tool": "get_portal_offices",
   "note": "2 offices found"
  },
  {
   "tool": "get_portal_renewals",
   "note": "No renewal in progress"
  },
  {
   "tool": "get_portal_services",
   "note": "Standard renewal is ₹200"
  },
  {
   "tool": "get_portal_slots",
   "note": "2 January is full. 9 January has room"
  }
 ],
 "body": [
  [
   "licence_id",
   "4471"
  ],
  [
   "service_code",
   "\"RENEW-STD\""
  ],
  [
   "slot_id",
   "704"
  ],
  [
   "declaration",
   "true"
  ]
 ],
 "bad_body": [
  [
   "licence_id",
   "4471"
  ],
  [
   "service_code",
   "\"RENEW-EXPRESS\""
  ],
  [
   "slot_id",
   "704"
  ],
  [
   "declaration",
   "true"
  ]
 ],
 "booked": {
  "when": "Saturday 9 January, 10:40",
  "fee": "₹200 at the counter",
  "reference": "DLQ-90211"
 }
};
