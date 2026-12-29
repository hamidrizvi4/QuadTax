import * as THREE from 'three';

import { MANILA } from './textures';

/** Paper: a plane that can curl. ``curl`` 0 is flat, 1 is a sheet held by one corner. */
export function makePaper(width: number, height: number, map: THREE.Texture) {
  const geometry = new THREE.PlaneGeometry(width, height, 20, 26);
  const position = geometry.attributes.position;
  const curled = position.clone();
  for (let i = 0; i < position.count; i++) {
    const u = position.getX(i) / width;
    const v = position.getY(i) / height;
    const along = u * 0.8 + v * 0.6; // bends across the diagonal, like a page in the hand
    curled.setZ(i, (0.95 * along * along + 0.12 * Math.sin(v * 5 + u * 2)) * width * 0.34);
  }
  const bent = geometry.clone();
  bent.setAttribute('position', curled);
  bent.computeVertexNormals();
  geometry.morphAttributes.position = [curled];
  geometry.morphAttributes.normal = [bent.attributes.normal];
  bent.dispose();

  const front = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ map, roughness: 0.92 }));
  const back = new THREE.Mesh(
    geometry,
    new THREE.MeshStandardMaterial({ color: '#f3f4f7', roughness: 0.95, side: THREE.BackSide }),
  );
  front.castShadow = front.receiveShadow = back.receiveShadow = true;
  const group = new THREE.Group();
  group.add(front, back);
  return Object.assign(group, {
    size: [width, height] as const,
    setCurl(amount: number) {
      front.morphTargetInfluences![0] = amount;
      back.morphTargetInfluences![0] = amount;
    },
  });
}
export type Paper = ReturnType<typeof makePaper>;

function roundedRect(w: number, h: number, r: number) {
  const shape = new THREE.Shape();
  const [x, y] = [-w / 2, -h / 2];
  shape.moveTo(x + r, y);
  shape.lineTo(x + w - r, y);
  shape.quadraticCurveTo(x + w, y, x + w, y + r);
  shape.lineTo(x + w, y + h - r);
  shape.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
  shape.lineTo(x + r, y + h);
  shape.quadraticCurveTo(x, y + h, x, y + h - r);
  shape.lineTo(x, y + r);
  shape.quadraticCurveTo(x, y, x + r, y);
  return shape;
}

export function makePassport(map: THREE.Texture) {
  const [w, h, d] = [1.06, 1.5, 0.075];
  const cover = new THREE.MeshStandardMaterial({ color: '#5a1724', roughness: 0.62 });
  const slab = (width: number, height: number, depth: number, material: THREE.Material) => {
    const mesh = new THREE.Mesh(
      new THREE.ExtrudeGeometry(roundedRect(width, height, 0.07), {
        depth,
        bevelEnabled: true,
        bevelSize: 0.008,
        bevelThickness: 0.008,
        bevelSegments: 3,
      }),
      material,
    );
    mesh.castShadow = mesh.receiveShadow = true;
    return mesh;
  };
  const back = slab(w, h, 0.01, cover);
  const pages = slab(w - 0.06, h - 0.06, d - 0.03, new THREE.MeshStandardMaterial({ color: '#f1ede2', roughness: 1 }));
  pages.position.z = 0.015;
  const front = slab(w, h, 0.01, cover);
  front.position.z = d;
  // Uses the cover art as the face of the front board.
  const face = new THREE.ShapeGeometry(roundedRect(w, h, 0.07));
  const uv = face.attributes.uv;
  for (let i = 0; i < uv.count; i++) uv.setXY(i, uv.getX(i) / w + 0.5, uv.getY(i) / h + 0.5);
  const art = new THREE.Mesh(face, new THREE.MeshStandardMaterial({ map, roughness: 0.55 }));
  art.position.z = d + 0.0195;
  art.receiveShadow = true;
  const group = new THREE.Group();
  group.add(back, pages, front, art);
  return group;
}

/** The glass that reads: a thick slab whose rounded rim bends whatever lies under it. */
export function makeLens(environment: THREE.Texture) {
  const geometry = new THREE.ExtrudeGeometry(roundedRect(1.0, 1.72, 0.4), {
    depth: 0.07,
    bevelEnabled: true,
    bevelSize: 0.075,
    bevelThickness: 0.075,
    bevelSegments: 14,
    curveSegments: 28,
  });
  geometry.center();
  return new THREE.Mesh(
    geometry,
    new THREE.MeshPhysicalMaterial({
      transmission: 1,
      thickness: 0.3,
      ior: 1.45,
      roughness: 0,
      dispersion: 2.5,
      color: '#ffffff',
      attenuationColor: '#bcd2ff',
      attenuationDistance: 1.6,
      specularIntensity: 1,
      clearcoat: 1,
      envMap: environment,
      envMapIntensity: 0.7,
    }),
  );
}

const ENV_W = 1.2;
const ENV_H = 1.56;

/** Flat mailer. ``open`` 1 = flap up with pages loose above, 0 = sealed. */
export function makeEnvelope(address: THREE.Texture, pages: THREE.Texture[]) {
  const kraft = (color = MANILA) =>
    new THREE.MeshStandardMaterial({ color, roughness: 0.9, side: THREE.DoubleSide });
  const body = new THREE.Mesh(new THREE.BoxGeometry(ENV_W, ENV_H, 0.004), kraft());
  const front = new THREE.Mesh(
    new THREE.PlaneGeometry(ENV_W, ENV_H),
    new THREE.MeshStandardMaterial({ map: address, roughness: 0.9 }),
  );
  front.rotation.y = Math.PI;
  front.position.z = -0.004;

  const pocketShape = new THREE.Shape();
  pocketShape.moveTo(-ENV_W / 2, -ENV_H / 2);
  pocketShape.lineTo(ENV_W / 2, -ENV_H / 2);
  pocketShape.lineTo(ENV_W / 2, ENV_H / 2 - 0.06);
  pocketShape.quadraticCurveTo(0, ENV_H / 2 - 0.2, -ENV_W / 2, ENV_H / 2 - 0.06);
  const pocket = new THREE.Mesh(new THREE.ShapeGeometry(pocketShape), kraft('#e6cc96'));
  pocket.position.z = 0.05;

  const flapShape = new THREE.Shape();
  flapShape.moveTo(-ENV_W / 2, 0);
  flapShape.lineTo(ENV_W / 2, 0);
  flapShape.lineTo(ENV_W / 2 - 0.13, -0.42);
  flapShape.quadraticCurveTo(ENV_W / 2 - 0.16, -0.47, ENV_W / 2 - 0.24, -0.47);
  flapShape.lineTo(-ENV_W / 2 + 0.24, -0.47);
  flapShape.quadraticCurveTo(-ENV_W / 2 + 0.16, -0.47, -ENV_W / 2 + 0.13, -0.42);
  const flap = new THREE.Mesh(new THREE.ShapeGeometry(flapShape), kraft('#f0dcb0'));
  flap.position.set(0, ENV_H / 2, 0.002);

  const sheets = pages.map((map, i) => {
    const mesh = new THREE.Mesh(
      new THREE.PlaneGeometry(1.08, 1.4),
      new THREE.MeshStandardMaterial({ map, roughness: 0.92, side: THREE.DoubleSide }),
    );
    mesh.position.z = 0.008 + (pages.length - i) * 0.009;
    mesh.castShadow = mesh.receiveShadow = true;
    return mesh;
  });

  const group = new THREE.Group();
  group.add(body, front, pocket, flap, ...sheets);
  for (const mesh of [body, pocket, flap]) mesh.castShadow = mesh.receiveShadow = true;

  return Object.assign(group, {
    /** pages: 0 above the envelope, 1 inside. seal: 0 flap up, 1 flap down. */
    pack(inside: number, seal: number) {
      sheets.forEach((mesh, i) => {
        const t = THREE.MathUtils.clamp(inside * (1 + 0.16 * (pages.length - 1)) - 0.16 * i, 0, 1);
        const eased = t * t * (3 - 2 * t);
        mesh.position.y = THREE.MathUtils.lerp(1.12 + i * 0.12, -0.03, eased);
        mesh.position.x = THREE.MathUtils.lerp((i - (pages.length - 1) / 2) * 0.16, 0, eased);
        mesh.rotation.z = THREE.MathUtils.lerp((i - (pages.length - 1) / 2) * -0.09, 0, eased);
      });
      flap.rotation.x = THREE.MathUtils.lerp(-Math.PI * 1.06, -0.02, seal);
      flap.position.z = THREE.MathUtils.lerp(0.002, 0.056, seal);
    },
  });
}
export type Envelope = ReturnType<typeof makeEnvelope>;
