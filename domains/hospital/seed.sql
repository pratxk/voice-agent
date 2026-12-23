-- Kgen Hospital mock data. Demo "today" = 2026-11-21.
-- Featured callers (caller mobile / patient DOB or UHID):
--   Pooja Patel    9811122233 -> father Ramesh Patel (DOB 1956-05-10, UHID KH100231)  access=billing
--                  admitted, insurance approved partially, discharge waiting on final insurance + pharmacy
--   Anil Verma     9822233344 = patient himself (DOB 1970-09-18, UHID KH100245)        access=self
--                  admitted, insurance in "query", bill high
--   Meera Joshi    9833344455 -> mother Sunita Joshi (DOB 1949-02-03, UHID KH100260)    access=full
--                  discharge-ready (all steps done), can book follow-up
--   Rahul Gupta    9844455566 = patient (DOB 1985-11-30, UHID KH100198)                 discharged last week, cash patient

CREATE TABLE patients (
  id INTEGER PRIMARY KEY, uhid TEXT NOT NULL UNIQUE, name TEXT NOT NULL, dob TEXT NOT NULL, mobile TEXT NOT NULL
);
CREATE TABLE contacts (
  id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL REFERENCES patients(id), name TEXT NOT NULL,
  mobile TEXT NOT NULL, relation TEXT NOT NULL, access TEXT NOT NULL CHECK (access IN ('full','billing'))
);
CREATE TABLE doctors (id INTEGER PRIMARY KEY, name TEXT NOT NULL, dept TEXT NOT NULL);
CREATE TABLE admissions (
  id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL REFERENCES patients(id), doctor_id INTEGER REFERENCES doctors(id),
  ward TEXT NOT NULL, bed TEXT NOT NULL, admitted_at TEXT NOT NULL, discharged_at TEXT,
  status TEXT NOT NULL CHECK (status IN ('admitted','discharge_initiated','discharged')),
  expected_discharge TEXT
);
CREATE TABLE bills (
  id INTEGER PRIMARY KEY, admission_id INTEGER NOT NULL UNIQUE REFERENCES admissions(id),
  deposit_paid_inr NUMERIC NOT NULL, status TEXT NOT NULL CHECK (status IN ('interim','final','settled'))
);
CREATE TABLE bill_items (
  id INTEGER PRIMARY KEY, bill_id INTEGER NOT NULL REFERENCES bills(id),
  category TEXT NOT NULL, description TEXT NOT NULL, amount_inr NUMERIC NOT NULL
);
CREATE TABLE insurance_claims (
  id INTEGER PRIMARY KEY, admission_id INTEGER NOT NULL UNIQUE REFERENCES admissions(id),
  insurer TEXT NOT NULL, tpa TEXT NOT NULL, policy_last4 TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('preauth_pending','preauth_approved','query','final_pending','final_approved','rejected')),
  approved_inr NUMERIC NOT NULL DEFAULT 0, query_note TEXT, updated_at TEXT NOT NULL
);
CREATE TABLE discharge_steps (
  admission_id INTEGER NOT NULL REFERENCES admissions(id),
  step TEXT NOT NULL CHECK (step IN ('doctor_summary','pharmacy_clearance','final_bill','insurance_final_approval','nursing_handover')),
  done INTEGER NOT NULL DEFAULT 0, note TEXT,
  PRIMARY KEY (admission_id, step)
);
CREATE TABLE slots (
  id INTEGER PRIMARY KEY, doctor_id INTEGER NOT NULL REFERENCES doctors(id), start TEXT NOT NULL,
  booked_patient_id INTEGER REFERENCES patients(id)
);
CREATE TABLE appointments (
  id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL REFERENCES patients(id), slot_id INTEGER NOT NULL UNIQUE REFERENCES slots(id),
  ref TEXT NOT NULL, action_id TEXT UNIQUE, created_at TEXT NOT NULL
);
CREATE TABLE requests (
  id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL REFERENCES patients(id), kind TEXT NOT NULL,
  channel TEXT NOT NULL, ref TEXT NOT NULL, action_id TEXT UNIQUE, created_at TEXT NOT NULL
);

INSERT INTO patients VALUES
 (1,'KH100231','Ramesh Patel','1956-05-10','9800000001'),
 (2,'KH100245','Anil Verma','1970-09-18','9822233344'),
 (3,'KH100260','Sunita Joshi','1949-02-03','9800000003'),
 (4,'KH100198','Rahul Gupta','1985-11-30','9844455566');

INSERT INTO contacts (patient_id,name,mobile,relation,access) VALUES
 (1,'Pooja Patel','9811122233','daughter','billing'),
 (3,'Meera Joshi','9833344455','daughter','full');

INSERT INTO doctors VALUES
 (1,'Dr Kavita Rao','Cardiology'),(2,'Dr Sameer Khan','Orthopaedics'),
 (3,'Dr Divya Nair','General Medicine'),(4,'Dr Vikram Singh','Neurology');

INSERT INTO admissions VALUES
 (1,1,1,'Cardiac ICU','C-12','2026-11-16 23:40',NULL,'discharge_initiated','2026-11-21'),
 (2,2,2,'Ortho Ward','O-07','2026-11-18 10:15',NULL,'admitted','2026-11-24'),
 (3,3,3,'General Ward','G-21','2026-11-17 14:00',NULL,'discharge_initiated','2026-11-21'),
 (4,4,4,'Neuro Ward','N-03','2026-11-08 09:30','2026-11-13 17:00','discharged',NULL);

INSERT INTO bills VALUES (1,1,50000,'interim'),(2,2,30000,'interim'),(3,3,20000,'final'),(4,4,40000,'settled');

INSERT INTO bill_items (bill_id,category,description,amount_inr) VALUES
 (1,'room','Cardiac ICU 5 days',87500),(1,'procedure','Angioplasty with 1 stent',165000),
 (1,'pharmacy','Medicines and consumables',38420),(1,'investigations','Lab tests, ECG, echo',22600),
 (1,'doctor','Consultation and visit charges',15000),
 (2,'room','Ortho ward 3 days',18000),(2,'procedure','Knee arthroscopy',95000),
 (2,'pharmacy','Medicines and implants',41250),(2,'investigations','MRI knee, X-ray, labs',16800),
 (3,'room','General ward 4 days',16000),(3,'pharmacy','Medicines',9350),
 (3,'investigations','Labs and chest X-ray',6400),(3,'doctor','Consultation charges',6000),
 (4,'room','Neuro ward 5 days',30000),(4,'investigations','MRI brain, EEG',24500),
 (4,'pharmacy','Medicines',11200),(4,'doctor','Consultation charges',8000);

INSERT INTO insurance_claims (admission_id,insurer,tpa,policy_last4,status,approved_inr,query_note,updated_at) VALUES
 (1,'Star Health','Medi Assist','8841','final_pending',250000,NULL,'2026-11-21 10:05'),
 (2,'HDFC ERGO','Paramount TPA','5520','query',0,'Insurer asked for previous knee X-ray reports and doctor''s note on injury date','2026-11-20 16:40'),
 (3,'Niva Bupa','Health India TPA','1290','final_approved',30000,NULL,'2026-11-21 09:15');

INSERT INTO discharge_steps VALUES
 (1,'doctor_summary',1,NULL),(1,'pharmacy_clearance',0,'Returning unused medicines'),
 (1,'final_bill',1,NULL),(1,'insurance_final_approval',0,'Sent to TPA at 10:05 today'),(1,'nursing_handover',1,NULL),
 (2,'doctor_summary',0,NULL),(2,'pharmacy_clearance',0,NULL),(2,'final_bill',0,NULL),
 (2,'insurance_final_approval',0,NULL),(2,'nursing_handover',0,NULL),
 (3,'doctor_summary',1,NULL),(3,'pharmacy_clearance',1,NULL),(3,'final_bill',1,NULL),
 (3,'insurance_final_approval',1,NULL),(3,'nursing_handover',1,NULL);

INSERT INTO slots (doctor_id,start,booked_patient_id) VALUES
 (1,'2026-11-28 10:00',NULL),(1,'2026-11-28 10:30',NULL),(1,'2026-11-28 11:00',2),
 (2,'2026-11-26 16:00',NULL),(2,'2026-11-27 16:00',NULL),
 (3,'2026-11-28 09:30',NULL),(3,'2026-11-28 12:00',NULL),(3,'2026-12-01 09:30',NULL),
 (4,'2026-11-27 11:00',NULL);
