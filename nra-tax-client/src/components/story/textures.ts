import * as THREE from 'three';

import FIELDS from './form-fields.json';

/** Everything printed on the paper objects. All data belongs to a made-up student. */

export const PEN = '#1c3fd0';
const INK = '#1a1d24';
const TYPED = '"Courier New", Courier, monospace';

type Ctx = CanvasRenderingContext2D;

export interface Sheet {
  texture: THREE.CanvasTexture;
  redraw: () => void;
}

function sheet(width: number, height: number, draw: (ctx: Ctx) => void, edge = true): Sheet {
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext('2d')!;
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 8;
  const redraw = () => {
    ctx.save();
    draw(ctx);
    ctx.restore();
    if (edge) {
      // White paper on a white page needs its cut edge.
      ctx.strokeStyle = 'rgba(16,19,26,.22)';
      ctx.lineWidth = width / 420;
      ctx.strokeRect(0, 0, width, height);
    }
    texture.needsUpdate = true;
  };
  redraw();
  return { texture, redraw };
}

const sans = () => getComputedStyle(document.body).fontFamily;

function label(ctx: Ctx, text: string, x: number, y: number, size = 17, color = INK, weight = 400) {
  ctx.font = `${weight} ${size}px ${sans()}`;
  ctx.fillStyle = color;
  ctx.fillText(text, x, y);
}
function typed(ctx: Ctx, text: string, x: number, y: number, size = 28, color = INK) {
  ctx.font = `700 ${size}px ${TYPED}`;
  ctx.fillStyle = color;
  ctx.fillText(text, x, y);
}
function paper(ctx: Ctx, w: number, h: number, tint = '#ffffff') {
  ctx.fillStyle = tint;
  ctx.fillRect(0, 0, w, h);
}

// ── W-2 ──────────────────────────────────────────────────────────────────

export const W2_SIZE = [1400, 920] as const;

/** x, y, w, h in canvas pixels, printed label, typed lines. */
type Box = [number, number, number, number, string, string[]?];
const W2: Box[] = [
  [40, 40, 330, 90, 'a  Employee’s social security number', ['123-45-6789']],
  [40, 130, 780, 80, 'b  Employer identification number (EIN)', ['13-5562308']],
  [40, 210, 780, 180, 'c  Employer’s name, address, and ZIP code', ['NEW YORK UNIVERSITY', '105 EAST 17TH STREET', 'NEW YORK NY 10003']],
  [40, 390, 780, 90, 'e  Employee’s name', ['MING CHEN']],
  [40, 480, 780, 170, 'f  Employee’s address and ZIP code', ['33 WASHINGTON SQ W RM 1204', 'NEW YORK NY 10011']],
  [820, 130, 270, 87, '1  Wages, tips, other comp.', ['25000.00']],
  [1090, 130, 270, 87, '2  Federal income tax withheld', ['3150.00']],
  [820, 217, 270, 87, '3  Social security wages', ['25000.00']],
  [1090, 217, 270, 87, '4  Social security tax withheld', ['1550.00']],
  [820, 304, 270, 86, '5  Medicare wages and tips', ['25000.00']],
  [1090, 304, 270, 86, '6  Medicare tax withheld', ['362.50']],
  [820, 390, 270, 130, '10  Dependent care benefits'],
  [1090, 390, 270, 130, '12a  See instructions'],
  [820, 520, 540, 130, '14  Other'],
  [40, 650, 130, 100, '15  State', ['NY']],
  [170, 650, 300, 100, 'Employer’s state ID', ['13-5562308']],
  [470, 650, 230, 100, '16  State wages', ['30000.00']],
  [700, 650, 220, 100, '17  State income tax', ['1050.40']],
  [920, 650, 220, 100, '18  Local wages'],
  [1140, 650, 220, 100, '19  Local income tax'],
];
const W2_FILLED = W2.filter((b) => b[5]);

/** Centre of a W-2 box as u, v (origin top left), for values that take off from it. */
export function w2Anchor(startsWith: string): [number, number] {
  const box = W2.find((b) => b[4].startsWith(startsWith))!;
  return [(box[0] + box[2] * 0.42) / W2_SIZE[0], (box[1] + box[3] * 0.7) / W2_SIZE[1]];
}

/** ``read``: share of the width the lens has passed, coming from the right. Boxes behind it turn blue. */
export function w2Sheet() {
  const state = { read: 0 };
  const isRead = (b: Box) => (b[0] + Math.min(b[2], 420) * 0.5) / W2_SIZE[0] > 1 - state.read;
  const s = sheet(...W2_SIZE, (ctx) => {
    paper(ctx, ...W2_SIZE);
    label(ctx, 'VOID', 410, 78, 17);
    label(ctx, 'OMB No. 1545-0008', 820, 100, 17);
    for (const box of W2) {
      const [x, y, w, h, name, lines] = box;
      const read = Boolean(lines) && isRead(box);
      if (read) {
        ctx.fillStyle = '#e4eaff';
        ctx.fillRect(x, y, w, h);
      }
      ctx.strokeStyle = INK;
      ctx.lineWidth = 1.8;
      ctx.strokeRect(x, y, w, h);
      label(ctx, name, x + 10, y + 23, 16.5);
      lines?.forEach((line, i) => typed(ctx, line, x + 14, y + 58 + i * 38, 29, read ? PEN : INK));
    }
    label(ctx, 'W-2', 90, 840, 78, INK, 800);
    label(ctx, 'Form', 40, 838, 20);
    label(ctx, 'Wage and Tax Statement', 270, 838, 30, INK, 600);
    label(ctx, '2025', 700, 845, 72, INK, 700);
    label(ctx, 'Copy B, to be filed with employee’s federal tax return', 900, 838, 17);
  });
  return {
    ...s,
    setRead(read: number) {
      const before = W2_FILLED.filter(isRead).length;
      state.read = read;
      if (W2_FILLED.filter(isRead).length !== before) s.redraw();
    },
  };
}

// ── The other papers ─────────────────────────────────────────────────────

export function form1042sSheet(): Sheet {
  const boxes: Box[] = [
    [40, 130, 200, 90, '1  Income code', ['20']],
    [240, 130, 300, 90, '2  Gross income', ['5000']],
    [540, 130, 240, 90, '3  Chapter indicator', ['3']],
    [780, 130, 280, 90, '3a  Exemption code', ['04']],
    [1060, 130, 300, 90, '3b  Tax rate', ['00.00']],
    [40, 220, 500, 90, '7a  Federal tax withheld', ['0']],
    [540, 220, 820, 90, '10  Total withholding credit', ['0']],
    [40, 310, 740, 90, '12d  Withholding agent’s name', ['NEW YORK UNIVERSITY']],
    [780, 310, 580, 90, '13b  Recipient’s country code', ['CH']],
    [40, 400, 740, 90, '13a  Recipient’s name', ['MING CHEN']],
    [780, 400, 580, 90, '13e  Recipient’s U.S. TIN', ['123-45-6789']],
    [40, 490, 1320, 90, '13c  Address', ['33 WASHINGTON SQ W RM 1204, NEW YORK NY 10011']],
    [40, 580, 660, 90, '17a  State income tax withheld'],
    [700, 580, 660, 90, '17c  Name of state'],
  ];
  return sheet(1400, 760, (ctx) => {
    paper(ctx, 1400, 760);
    label(ctx, 'Form', 40, 96, 20);
    label(ctx, '1042-S', 92, 98, 58, INK, 800);
    label(ctx, 'Foreign Person’s U.S. Source Income Subject to Withholding', 330, 92, 26, INK, 600);
    label(ctx, '2025', 1230, 100, 58, INK, 700);
    for (const [x, y, w, h, name, lines] of boxes) {
      ctx.strokeStyle = INK;
      ctx.lineWidth = 1.8;
      ctx.strokeRect(x, y, w, h);
      label(ctx, name, x + 10, y + 23, 16.5);
      lines?.forEach((line, i) => typed(ctx, line, x + 14, y + 64 + i * 36, 29));
    }
    label(ctx, 'Copy B for recipient', 40, 720, 18);
  });
}

export function i94Sheet(): Sheet {
  return sheet(1000, 1294, (ctx) => {
    paper(ctx, 1000, 1294);
    label(ctx, 'I-94 Travel History', 90, 150, 52, INK, 700);
    label(ctx, 'Results for traveler', 90, 205, 24, '#5b6270');
    const facts = [
      ['Name', 'CHEN, MING'],
      ['Document number', 'EJ4829017'],
      ['Country of citizenship', 'China'],
      ['Class of admission', 'F1'],
      ['Admit until', 'D/S'],
    ];
    facts.forEach(([k, v], i) => {
      label(ctx, k, 90, 300 + i * 56, 26, '#5b6270');
      typed(ctx, v, 470, 300 + i * 56, 30);
    });
    ctx.fillStyle = '#e9eef6';
    ctx.fillRect(90, 610, 820, 56);
    label(ctx, 'Date', 112, 647, 25, INK, 600);
    label(ctx, 'Type', 400, 647, 25, INK, 600);
    label(ctx, 'Location', 650, 647, 25, INK, 600);
    const trips = [
      ['2025-08-24', 'Arrival', 'NYC'],
      ['2025-06-02', 'Departure', 'NYC'],
      ['2024-08-21', 'Arrival', 'NYC'],
      ['2024-05-28', 'Departure', 'NYC'],
      ['2023-08-19', 'Arrival', 'NYC'],
    ];
    trips.forEach((row, i) => {
      const y = 712 + i * 62;
      row.forEach((cell, j) => typed(ctx, cell, [112, 400, 650][j], y, 28));
      ctx.fillStyle = 'rgba(16,19,26,.14)';
      ctx.fillRect(90, y + 20, 820, 1.5);
    });
  });
}

export function i20Sheet(): Sheet {
  return sheet(1000, 1294, (ctx) => {
    paper(ctx, 1000, 1294, '#f4faf5');
    label(ctx, 'I-20, Certificate of Eligibility', 80, 120, 40, INK, 700);
    label(ctx, 'for Nonimmigrant Student Status', 80, 168, 30, INK, 500);
    const blocks: [string, [string, string][]][] = [
      ['STUDENT', [['Surname', 'CHEN'], ['Given name', 'MING'], ['Country of citizenship', 'CHINA'], ['Date of birth', '14 MARCH 1999']]],
      ['SCHOOL', [['School name', 'New York University'], ['Address', '383 Lafayette Street'], ['Official', 'Laura Bennett']]],
      ['PROGRAM', [['Education level', 'DOCTORATE'], ['Major', 'Physics 40.0801'], ['Start', '02 SEPTEMBER 2023'], ['End', '31 MAY 2028']]],
    ];
    let y = 240;
    for (const [title, rows] of blocks) {
      ctx.fillStyle = '#2d5a3f';
      ctx.fillRect(80, y, 840, 40);
      label(ctx, title, 98, y + 28, 22, '#fff', 600);
      y += 84;
      for (const [k, v] of rows) {
        label(ctx, k, 98, y, 24, '#4c5a51');
        typed(ctx, v, 430, y, 27);
        y += 50;
      }
      y += 14;
    }
  });
}

export function passportSheet(): Sheet {
  return sheet(700, 990, (ctx) => {
    paper(ctx, 700, 990, '#6b1c2b');
    const gold = '#dcb873';
    ctx.textAlign = 'center';
    ctx.letterSpacing = '14px';
    label(ctx, 'PASSPORT', 357, 220, 56, gold, 600);
    ctx.strokeStyle = gold;
    ctx.lineWidth = 7;
    ctx.beginPath();
    ctx.arc(350, 510, 150, 0, 7);
    ctx.moveTo(412, 510);
    ctx.ellipse(350, 510, 62, 150, 0, 0, 7);
    ctx.moveTo(200, 510);
    ctx.lineTo(500, 510);
    ctx.moveTo(222, 432);
    ctx.lineTo(478, 432);
    ctx.moveTo(222, 588);
    ctx.lineTo(478, 588);
    ctx.stroke();
    ctx.lineWidth = 5;
    ctx.strokeRect(310, 790, 80, 54);
    ctx.beginPath();
    ctx.arc(350, 817, 14, 0, 7);
    ctx.stroke();
  });
}

// ── Form 1040-NR ─────────────────────────────────────────────────────────

interface FormField {
  box: number[]; // x, y, w, h as a share of the page
  text?: string;
  right?: boolean;
  check?: boolean;
}
export const FORM_FIELDS = FIELDS as FormField[];

function drawField(ctx: Ctx, f: FormField, W: number, H: number, shown = 1) {
  const [x, y, w, h] = [f.box[0] * W, f.box[1] * H, f.box[2] * W, f.box[3] * H];
  if (f.check) {
    ctx.strokeStyle = PEN;
    ctx.lineWidth = W * 0.0026;
    ctx.lineCap = 'round';
    ctx.beginPath();
    ctx.moveTo(x + w * 0.1, y + h * 0.1);
    ctx.lineTo(x + w * 0.9, y + h * 0.9);
    ctx.moveTo(x + w * 0.9, y + h * 0.1);
    ctx.lineTo(x + w * 0.1, y + h * 0.9);
    ctx.stroke();
    return;
  }
  const text = f.text!.slice(0, Math.ceil(f.text!.length * shown));
  ctx.font = `700 ${h * 0.86}px ${TYPED}`;
  ctx.fillStyle = PEN;
  const pad = W * 0.003;
  const left = f.right ? x + w - pad - ctx.measureText(f.text!).width : x + pad;
  ctx.fillText(text, left, y + h * 0.8);
}

/** The real 2025 form, filled by pen as ``setFill`` goes from 0 to the number of fields. */
export function formSheet(blank: HTMLImageElement, width: number) {
  const height = Math.round((width * blank.height) / blank.width);
  const landed = new Set<number>();
  let fill = 0;
  const s = sheet(width, height, (ctx) => {
    ctx.drawImage(blank, 0, 0, width, height);
    FORM_FIELDS.forEach((f, i) => {
      const shown = landed.has(i) ? 1 : Math.min(1, fill - i);
      if (shown > 0) drawField(ctx, f, width, height, shown);
    });
  });
  return {
    ...s,
    set(nextFill: number, nextLanded: Set<number>) {
      const quantized = Math.round(nextFill * 6) / 6;
      if (quantized === fill && [...nextLanded].every((i) => landed.has(i)) && nextLanded.size === landed.size) return;
      fill = quantized;
      landed.clear();
      nextLanded.forEach((i) => landed.add(i));
      s.redraw();
    },
  };
}

/** One value in blue ink on nothing, for the flight from the W-2 to the form. */
export function valueTexture(text: string) {
  const size = 64;
  const ctx = document.createElement('canvas').getContext('2d')!;
  ctx.font = `700 ${size}px ${TYPED}`;
  const width = Math.ceil(ctx.measureText(text).width) + 24;
  const s = sheet(width, 96, (c) => {
    c.clearRect(0, 0, width, 96);
    typed(c, text, 12, 68, size, PEN);
  }, false);
  return { texture: s.texture, aspect: width / 96 };
}

// ── Envelopes ────────────────────────────────────────────────────────────

export const MANILA = '#ecd5a4';
const STAMPED = '#122a96'; // the pen, as it looks on brown paper

export function envelopeSheet(title: string, address: string[]): Sheet {
  return sheet(720, 936, (ctx) => {
    paper(ctx, 720, 936, MANILA);
    label(ctx, 'MING CHEN', 48, 72, 22, STAMPED, 500);
    label(ctx, '33 Washington Sq W Rm 1204', 48, 102, 22, STAMPED, 500);
    label(ctx, 'New York NY 10011', 48, 132, 22, STAMPED, 500);
    ctx.fillStyle = '#fff';
    ctx.fillRect(590, 44, 88, 108);
    ctx.fillStyle = '#b9371f';
    ctx.fillRect(600, 54, 68, 88);
    label(ctx, 'US', 615, 108, 34, '#fff', 700);
    address.forEach((line, i) => label(ctx, line, 74, 430 + i * 50, 36, STAMPED, 600));
    label(ctx, title, 48, 884, 26, '#7a6233', 600);
  });
}
