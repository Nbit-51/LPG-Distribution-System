(() => {
  'use strict';

  const facilities = {
    hub: { label: 'Central supply hub', description: 'Cylinder intake, stock reservations and onward dispatch.', position: [-1, 0, -1], radius: 3.8 },
    'depot-west': { label: 'West distribution depot', description: 'Local cylinder storage and scheduled replenishment from the hub.', position: [-8, 0, -1], radius: 2.3 },
    'depot-east': { label: 'East distribution depot', description: 'Neighbourhood dispatch and inventory movement between facilities.', position: [6, 0, -5], radius: 2.3 },
    homes: { label: 'Household district', description: 'Refill requests, agent approval and verified cylinder handovers.', position: [6, 0, 6], radius: 3.2 }
  };
  const stages = [
    { role: 'Consumer', title: 'Your refill starts here.', description: 'Submit cylinder requirements and a service address. Your agency checks account eligibility and availability before the request proceeds.', icon: 'clipboard-text', facility: 'homes' },
    { role: 'Agency / allocation', title: 'Available supply meets considered demand.', description: 'The agency allocates available cylinders using its configured priority policy. Supply limits and waiting time are part of the decision, not hidden behind a confirmation screen.', icon: 'stack-2', facility: 'hub' },
    { role: 'Consumer + delivery agent', title: 'Know who is making the handover.', description: 'An approved agent accepts the assignment. The consumer reviews the proposed agent and can approve or reject them; a rejected assignment returns to the agency for reassignment.', icon: 'user-check', facility: 'depot-east' },
    { role: 'Delivery operations', title: 'A clear departure, an accountable route.', description: 'After the required approvals, the agent starts delivery. The portal records dispatch status and operational updates. It does not imply real-time vehicle location sharing.', icon: 'truck-delivery', facility: 'depot-west' },
    { role: 'Consumer + delivery agent', title: 'The journey ends with verification.', description: 'An expiring one-time verification confirms the cylinder handover. Delivery records retain the outcome, while problems can be raised through the support workflow.', icon: 'shield-check', facility: 'homes' }
  ];
  const stage = document.getElementById('network-stage');
  if (!stage) return;
  const hero = stage.closest('.hero');
  const select = document.getElementById('facility-select');
  const description = document.getElementById('facility-description');
  const tooltip = document.getElementById('facility-tooltip');
  const pauseButton = document.getElementById('scene-pause');
  const motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
  let selectionChanged = () => {};
  let selectedFacility = 'hub';

  function selectFacility(id) {
    if (!facilities[id]) return;
    selectedFacility = id;
    select.value = id;
    description.textContent = facilities[id].description;
    stage.dataset.facility = id;
    selectionChanged(id);
  }
  select.addEventListener('change', () => selectFacility(select.value));
  selectFacility('hub');

  function sceneSpace() {
    const heroTop = hero.getBoundingClientRect().top;
    const top = hero.querySelector('.hero-actions').getBoundingClientRect().bottom - heroTop + 12;
    const bottom = hero.querySelector('.scene-inspector').getBoundingClientRect().top - heroTop - 16;
    return { top, bottom, height: Math.max(80, bottom - top), middle: (top + bottom) / 2 };
  }
  function layoutFallback() {
    const fallback = stage.querySelector('.network-fallback');
    if (stage.clientWidth <= 900) {
      const space = sceneSpace();
      fallback.style.top = `${space.top}px`;
      fallback.style.height = `${space.height}px`;
    } else {
      fallback.style.removeProperty('top');
      fallback.style.removeProperty('height');
    }
  }
  new ResizeObserver(layoutFallback).observe(hero);
  document.fonts?.ready.then(layoutFallback);
  layoutFallback();

  const tabs = [...document.querySelectorAll('[data-step]')];
  let currentStep = 0;
  function setStep(index, focus = false) {
    currentStep = Math.max(0, Math.min(stages.length - 1, index));
    const item = stages[currentStep];
    tabs.forEach((tab, i) => {
      tab.setAttribute('aria-selected', String(i === currentStep));
      tab.tabIndex = i === currentStep ? 0 : -1;
    });
    document.getElementById('journey-role').textContent = item.role;
    document.getElementById('journey-title').textContent = item.title;
    document.getElementById('journey-description').textContent = item.description;
    document.getElementById('journey-icon').className = `ti ti-${item.icon}`;
    document.getElementById('journey-number').textContent = `0${currentStep + 1} / 05`;
    document.getElementById('journey-panel').setAttribute('aria-labelledby', `journey-tab-${currentStep}`);
    document.getElementById('journey-prev').disabled = currentStep === 0;
    document.getElementById('journey-next').disabled = currentStep === stages.length - 1;
    selectFacility(item.facility);
    if (focus) tabs[currentStep].focus({ preventScroll: true });
  }
  tabs.forEach((tab, index) => {
    tab.addEventListener('click', () => setStep(index));
    tab.addEventListener('keydown', event => {
      const keys = ['ArrowLeft', 'ArrowRight', 'Home', 'End'];
      if (!keys.includes(event.key)) return;
      event.preventDefault();
      const target = event.key === 'Home' ? 0 : event.key === 'End' ? stages.length - 1 : (index + (event.key === 'ArrowRight' ? 1 : -1) + stages.length) % stages.length;
      setStep(target, true);
      tabs[target].scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'instant' });
    });
  });
  document.getElementById('journey-prev').addEventListener('click', () => setStep(currentStep - 1));
  document.getElementById('journey-next').addEventListener('click', () => setStep(currentStep + 1));

  const menuButton = document.querySelector('.menu-toggle');
  const mobileNav = document.getElementById('mobile-nav');
  const closeMenu = () => { mobileNav.hidden = true; menuButton.setAttribute('aria-expanded', 'false'); menuButton.setAttribute('aria-label', 'Open navigation'); };
  menuButton.addEventListener('click', () => {
    const expanded = menuButton.getAttribute('aria-expanded') !== 'true';
    menuButton.setAttribute('aria-expanded', String(expanded));
    menuButton.setAttribute('aria-label', expanded ? 'Close navigation' : 'Open navigation');
    mobileNav.hidden = !expanded;
  });
  mobileNav.querySelectorAll('a').forEach(link => link.addEventListener('click', closeMenu));
  document.addEventListener('keydown', event => { if (event.key === 'Escape' && !mobileNav.hidden) { closeMenu(); menuButton.focus(); } });

  function staticFallback(reason) {
    stage.classList.remove('is-ready');
    stage.dataset.renderer = 'static';
    stage.dataset.reason = reason;
    stage.dataset.motion = 'static';
    pauseButton.hidden = true;
    tooltip.hidden = true;
  }

  async function loadScene() {
    if (navigator.connection?.saveData || (navigator.deviceMemory && navigator.deviceMemory <= 2)) {
      staticFallback('low-resource');
      return;
    }
    try {
      const probe = document.createElement('canvas');
      const context = probe.getContext('webgl2', { failIfMajorPerformanceCaveat: true });
      if (!context) { staticFallback('webgl-unavailable'); return; }
      context.getExtension('WEBGL_lose_context')?.loseContext();
      const THREE = await import('https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js');
      buildScene(THREE);
    } catch (error) {
      staticFallback('scene-unavailable');
      console.info('The illustrative network is using its local static fallback.');
    }
  }

  function buildScene(T) {
    const canvas = document.getElementById('network-canvas');
    let narrow = stage.clientWidth <= 900;
    let reduced = motionQuery.matches;
    let paused = false;
    let visible = true;
    let disposed = false;
    let frame = 0;
    let lastTime = 0;
    let elapsed = reduced ? 5 : 0;
    let lastRender = 0;
    const renderer = new T.WebGLRenderer({ canvas, antialias: !narrow, alpha: true, powerPreference: 'low-power' });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, narrow ? 1.35 : 1.65));
    renderer.outputColorSpace = T.SRGBColorSpace;
    renderer.toneMapping = T.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.2;
    renderer.shadowMap.enabled = !narrow;
    renderer.shadowMap.type = T.PCFSoftShadowMap;
    const scene = new T.Scene();
    const camera = new T.OrthographicCamera(-20, 20, 12, -12, .1, 150);
    const world = new T.Group();
    world.scale.setScalar(.8);
    scene.add(world);
    scene.add(new T.HemisphereLight(0xe5eee0, 0x34453d, 2.3));
    const sun = new T.DirectionalLight(0xffe0ac, 3.3);
    sun.position.set(-8, 18, 13);
    sun.castShadow = !narrow;
    sun.shadow.mapSize.set(1024, 1024);
    sun.shadow.camera.left = sun.shadow.camera.bottom = -18;
    sun.shadow.camera.right = sun.shadow.camera.top = 18;
    sun.shadow.normalBias = .04;
    sun.shadow.bias = -.0003;
    scene.add(sun);
    const fill = new T.DirectionalLight(0xa5d8c4, 1.1);
    fill.position.set(12, 7, -7);
    scene.add(fill);

    const materials = {};
    const material = (name, color, extra = {}) => materials[name] = new T.MeshStandardMaterial({ color, roughness: .85, metalness: .12, ...extra });
    material('base', 0x303c36); material('edge', 0x506052); material('road', 0x28322d);
    material('concrete', 0x778476); material('warehouse', 0x537268); material('roof', 0x99a58d);
    material('metal', 0xc4bb9a, { roughness: .45, metalness: .5 }); material('amber', 0xd9a159);
    material('teal', 0x548c7b); material('house', 0xc4c4ad); material('houseAlt', 0x8b9e88);
    material('houseRoof', 0x487465); material('dark', 0x1d2a24); material('cylinder', 0xcf6746);
    material('rubber', 0x16231d); material('wood', 0x796a47); material('leaf', 0x476d4c);
    material('light', 0xf0cb87, { emissive: 0xe5a44f, emissiveIntensity: .5 });
    material('route', 0x80b6a3, { emissive: 0x4b9b7c, emissiveIntensity: .5 });
    material('shipment', 0xe9b463, { emissive: 0xc38735, emissiveIntensity: .5 });
    const boxGeometry = new T.BoxGeometry(1, 1, 1);
    const cylinderGeometry = new T.CylinderGeometry(.1, .1, 1, 8);
    const roofShape = new T.Shape();
    roofShape.moveTo(-.5, 0); roofShape.lineTo(0, .45); roofShape.lineTo(.5, 0); roofShape.closePath();
    const roofGeometry = new T.ExtrudeGeometry(roofShape, { depth: 1, bevelEnabled: false, steps: 1 });
    roofGeometry.translate(0, 0, -.5);
    const objects = [];
    const picking = [];
    const windows = [];
    const cylinderPositions = [];

    function box(parent, x, y, z, w, h, d, mat, shadow = true) {
      const mesh = new T.Mesh(boxGeometry, materials[mat]);
      mesh.position.set(x, y, z); mesh.scale.set(w, h, d);
      mesh.castShadow = shadow; mesh.receiveShadow = true;
      parent.add(mesh);
      return mesh;
    }
    function instance(geometry, mat, positions, scale = [1, 1, 1], rotation = null) {
      const mesh = new T.InstancedMesh(geometry, materials[mat], positions.length);
      const transform = new T.Object3D();
      positions.forEach((position, index) => {
        transform.position.set(...position); transform.scale.set(...scale);
        transform.rotation.set(...(rotation || [0, 0, 0])); transform.updateMatrix();
        mesh.setMatrixAt(index, transform.matrix);
      });
      mesh.castShadow = true; mesh.receiveShadow = true;
      world.add(mesh);
      return mesh;
    }
    box(world, 0, -.4, 0, 23.5, .7, 20.5, 'base');
    box(world, 0, -.76, 0, 23.7, .1, 20.7, 'edge');
    [-5, 3.2].forEach(x => box(world, x, .01, 0, 1.3, .035, 19.8, 'road', false));
    [2.5, -6.5].forEach(z => box(world, 0, .015, z, 23, .035, 1.3, 'road', false));
    const stripes = [];
    for (let z = -9; z < 10; z += 1.2) [-5, 3.2].forEach(x => stripes.push([x, .04, z]));
    instance(boxGeometry, 'metal', stripes, [.045, .02, .36]);
    const crossStripes = [];
    for (let x = -11; x < 11; x += 1.2) [2.5, -6.5].forEach(z => crossStripes.push([x, .043, z]));
    instance(boxGeometry, 'metal', crossStripes, [.36, .02, .045]);

    function warehouse(id, x, z, w, d, h) {
      const group = new T.Group(); group.position.set(x, 0, z); world.add(group);
      box(group, 0, .08, .3, w + 1, .16, d + 1.5, 'concrete');
      const wall = box(group, 0, h / 2 + .16, 0, w, h, d, 'warehouse');
      wall.userData.facility = id; picking.push(wall);
      const roof = new T.Mesh(roofGeometry, materials.roof);
      roof.scale.set(w + .25, .8, d + .25); roof.position.y = h + .16;
      roof.castShadow = true; group.add(roof);
      box(group, 0, h + .16, 0, w + .25, .1, d + .25, 'amber');
      for (let i = 0; i < 3; i++) {
        box(group, -w / 2 + .5 + i * (w - 1) / 2, .8, d / 2 + .02, .55, 1.3, .04, 'metal', false);
        box(group, -w / 2 + .5 + i * (w - 1) / 2, 1.65, d / 2 + .04, .55, .14, .045, 'light', false);
      }
      for (let i = 0; i < 5; i++) box(group, -w / 2 + .2 + i * (w - .4) / 4, h * .55, -d / 2 -.025, .035, h * .9, .04, 'edge', false);
      group.userData.delay = id === 'hub' ? .05 : .45;
      objects.push(group);
      return group;
    }
    const hub = warehouse('hub', -1, -1, 5.2, 3, 2.5);
    warehouse('depot-west', -8, -1, 3.5, 2.7, 1.65);
    warehouse('depot-east', 6, -4.6, 3.7, 2.7, 1.8);
    box(hub, -1.5, 3.05, -.5, 1.2, .16, .9, 'teal');
    box(hub, .1, 3.05, -.5, 1.2, .16, .9, 'teal');
    box(hub, 1.9, 3.4, -.7, .13, 1.4, .13, 'metal');
    box(hub, 1.9, 4.12, -.7, .24, .12, .24, 'light');
    const signCanvas = document.createElement('canvas'); signCanvas.width = 512; signCanvas.height = 96;
    const signContext = signCanvas.getContext('2d');
    signContext.fillStyle = '#263c32'; signContext.fillRect(0, 0, 512, 96);
    signContext.fillStyle = '#edc47e'; signContext.font = 'bold 42px Arial'; signContext.textAlign = 'center'; signContext.fillText('LPG / SUPPLY HUB', 256, 62);
    const signTexture = new T.CanvasTexture(signCanvas); signTexture.colorSpace = T.SRGBColorSpace;
    const signMaterial = new T.MeshBasicMaterial({ map: signTexture });
    const sign = new T.Mesh(new T.PlaneGeometry(2.7, .51), signMaterial);
    sign.position.set(0, 2.2, 1.526); hub.add(sign);

    function cylinderRack(x, z, columns, rows) {
      box(world, x + (columns - 1) * .45 / 2, .1, z + (rows - 1) * .42 / 2, columns * .45 + .1, .12, rows * .42 + .1, 'wood');
      for (let a = 0; a < columns; a++) for (let b = 0; b < rows; b++) cylinderPositions.push([x + a * .45, .17, z + b * .42]);
    }
    cylinderRack(-3, 1, 8, 2); cylinderRack(-9.3, .7, 5, 2); cylinderRack(5, -2.7, 5, 2);
    const bodyPoints = [[.13, 0], [.17, .045], [.185, .12], [.185, .4], [.17, .47], [.1, .53], [.055, .54]].map(p => new T.Vector2(...p));
    const lpgGeometry = new T.LatheGeometry(bodyPoints, 12);
    instance(lpgGeometry, 'cylinder', cylinderPositions);
    const ringGeometry = new T.TorusGeometry(.12, .018, 5, 12);
    instance(ringGeometry, 'cylinder', cylinderPositions.map(([x, y, z]) => [x, y + .65, z]), [1, 1, 1], [Math.PI / 2, 0, 0]);
    instance(boxGeometry, 'cylinder', cylinderPositions.flatMap(([x, y, z]) => [[x - .1, y + .58, z], [x + .1, y + .58, z]]), [.025, .16, .04]);
    instance(cylinderGeometry, 'metal', cylinderPositions.map(([x, y, z]) => [x, y + .57, z]), [.3, .09, .3]);

    const housePositions = [[5, 4.6], [7.7, 4.6], [10.1, 4.6], [5, 7.8], [7.7, 7.8], [10.1, 7.8], [-8.8, 5.3], [-6.7, 5.3], [-8.8, 8.1], [-6.7, 8.1], [-1.9, -8.6], [.5, -8.6], [5, -8.7], [7.5, -8.7]];
    housePositions.forEach(([x, z], i) => {
      const group = new T.Group(); group.position.set(x, 0, z); world.add(group);
      const h = i % 3 === 0 ? 1.65 : 1.25;
      box(group, 0, .08, 0, 1.9, .16, 1.8, 'concrete');
      const house = box(group, 0, h / 2 + .16, 0, 1.5, h, 1.45, i % 2 ? 'house' : 'houseAlt');
      house.userData.facility = 'homes'; picking.push(house);
      const roof = new T.Mesh(roofGeometry, materials.houseRoof);
      roof.position.y = h + .16; roof.scale.set(1.8, 1, 1.75); roof.castShadow = true; group.add(roof);
      box(group, .35, .54, .75, .4, .82, .035, 'dark', false);
      windows.push([x - .35, .94, z + .75], [x + .77, .94, z - .2]);
      box(group, -.48, h + .42, -.3, .18, .65, .2, 'metal');
      group.userData.delay = .85 + (i % 4) * .12; objects.push(group);
    });
    instance(boxGeometry, 'light', windows.filter((_, i) => i % 2 === 0), [.3, .38, .025]);
    instance(boxGeometry, 'light', windows.filter((_, i) => i % 2 !== 0), [.025, .38, .3]);

    const trees = [[-10.8, -8.5], [-9.2, -8.5], [-7.3, -8.5], [-10.7, 3.9], [-10.6, 7.4], [1.5, 5], [1.5, 7], [1.5, 9], [10.8, -7.7], [10.8, -5.9], [10.7, -3.8], [-3.9, 7.6], [-2.1, 7.6], [-.6, 7.6]];
    instance(cylinderGeometry, 'wood', trees.map(([x, z]) => [x, .5, z]), [.6, 1, .6]);
    instance(new T.ConeGeometry(.48, 1.35, 6), 'leaf', trees.map(([x, z]) => [x, 1.25, z]));
    const lamps = [[-4, 4], [-4, -4.8], [2.2, -8], [2.2, 4], [9, 1.5], [-9.8, 1.5], [9, -7.4]];
    instance(cylinderGeometry, 'metal', lamps.map(([x, z]) => [x, 1.1, z]), [.4, 2.2, .4]);
    instance(boxGeometry, 'light', lamps.map(([x, z]) => [x, 2.2, z]), [.3, .08, .3]);

    const routePoints = [
      [[-8, 2.5], [-5, 2.5], [-5, -6.5], [3.2, -6.5], [3.2, 2.5], [-8, 2.5]],
      [[-1, 2.5], [10, 2.5], [3.2, 2.5], [3.2, -6.5], [6, -6.5], [3.2, -6.5], [3.2, 2.5], [-1, 2.5]]
    ];
    const routes = routePoints.map(points => {
      const path = new T.CurvePath();
      for (let i = 1; i < points.length; i++) path.add(new T.LineCurve3(new T.Vector3(points[i - 1][0], .08, points[i - 1][1]), new T.Vector3(points[i][0], .08, points[i][1])));
      const mesh = new T.Mesh(new T.TubeGeometry(path, 120, .026, 4, false), materials.route);
      world.add(mesh);
      return { path, mesh, length: path.getLength() };
    });
    function truck() {
      const group = new T.Group();
      box(group, 0, .31, 0, 1.5, .16, .72, 'dark');
      box(group, -.23, .48, 0, 1.04, .13, .76, 'amber');
      box(group, .57, .6, 0, .47, .58, .72, 'amber');
      box(group, .81, .72, 0, .018, .23, .58, 'dark', false);
      box(group, .83, .37, 0, .04, .07, .68, 'metal', false);
      [-.55, .54].forEach(x => [-.39, .39].forEach(z => {
        const wheel = new T.Mesh(new T.CylinderGeometry(.18, .18, .11, 10), materials.rubber);
        wheel.rotation.x = Math.PI / 2; wheel.position.set(x, .23, z); group.add(wheel);
      }));
      [-.52, -.04].forEach(x => [-.2, .2].forEach(z => {
        const cylinder = new T.Mesh(lpgGeometry, materials.cylinder); cylinder.scale.setScalar(.72); cylinder.position.set(x, .55, z); group.add(cylinder);
      }));
      world.add(group);
      return group;
    }
    const trucks = [0, 1, 2].map(i => ({ group: truck(), route: routes[i % routes.length], offset: i * .31 }));
    const shipmentMesh = new T.InstancedMesh(boxGeometry, materials.shipment, 8); world.add(shipmentMesh);
    const shipmentTransform = new T.Object3D();
    const marker = new T.Mesh(new T.TorusGeometry(1, .025, 5, 64), materials.shipment);
    marker.rotation.x = -Math.PI / 2; marker.position.y = .13; world.add(marker);
    const raycaster = new T.Raycaster();
    const pointer = new T.Vector2();
    const cameraTarget = new T.Vector3();
    const cameraPosition = new T.Vector3();
    const baseTarget = new T.Vector3();
    const mouse = { x: 0, y: 0 };
    let scroll = 0;

    function moveSelection(id) {
      const item = facilities[id];
      marker.position.set(item.position[0], .13, item.position[2]);
      marker.scale.setScalar(item.radius);
      renderStill();
    }
    selectionChanged = moveSelection;
    function size() {
      narrow = stage.clientWidth <= 900;
      const width = stage.clientWidth;
      const height = stage.clientHeight;
      const aspect = width / height;
      const space = narrow ? sceneSpace() : null;
      const vertical = narrow ? Math.max(26 / aspect, 16 * height / space.height) : 26;
      camera.left = -vertical * aspect / 2; camera.right = vertical * aspect / 2;
      camera.top = vertical / 2; camera.bottom = -vertical / 2;
      camera.updateProjectionMatrix();
      const targetHeight = narrow ? (.7 + (space.middle / height - .5) * vertical) / .83 : 0;
      baseTarget.set(narrow ? 0 : -7, targetHeight, narrow ? 0 : 4.5);
      renderer.shadowMap.enabled = !narrow;
      sun.castShadow = !narrow;
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, narrow ? 1.35 : 1.65));
      renderer.setSize(width, height, false);
      updateCamera(true);
      renderStill();
    }
    function updateCamera(immediate = false) {
      cameraTarget.copy(baseTarget);
      if (!reduced) cameraTarget.add(new T.Vector3(mouse.x * .55 + scroll * .75, -mouse.y * .25 + scroll * .6, scroll * .8));
      cameraPosition.copy(cameraTarget).add(new T.Vector3(22, 24, 28));
      if (immediate) camera.position.copy(cameraPosition);
      else camera.position.lerp(cameraPosition, .045);
      camera.lookAt(cameraTarget);
    }
    function updateGeometry() {
      objects.forEach(object => {
        const progress = Math.max(0, Math.min(1, (elapsed - object.userData.delay) / 1.15));
        const eased = 1 - Math.pow(1 - progress, 3);
        object.scale.y = Math.max(.01, eased);
      });
      routes.forEach(route => { route.mesh.visible = elapsed > 1.3; });
      trucks.forEach((item, i) => {
        const progress = (elapsed * (i === 0 ? .8 : 1) / item.route.length + item.offset) % 1;
        const point = item.route.path.getPointAt(progress);
        const tangent = item.route.path.getTangentAt(progress);
        item.group.position.copy(point); item.group.position.y = .04;
        item.group.rotation.y = -Math.atan2(tangent.z, tangent.x);
        item.group.visible = elapsed > 1.65;
      });
      for (let i = 0; i < 8; i++) {
        const route = routes[i % routes.length];
        const point = route.path.getPointAt((elapsed * 1.2 / route.length + i / 8) % 1);
        shipmentTransform.position.copy(point); shipmentTransform.position.y = .16;
        shipmentTransform.scale.set(.12, .12, .12); shipmentTransform.updateMatrix();
        shipmentMesh.setMatrixAt(i, shipmentTransform.matrix);
      }
      shipmentMesh.instanceMatrix.needsUpdate = true;
      shipmentMesh.visible = elapsed > 1.5;
    }
    function draw() {
      updateCamera(); updateGeometry(); renderer.render(scene, camera);
      stage.dataset.frames = String(Number(stage.dataset.frames || 0) + 1);
    }
    function renderStill() { if (!disposed && (paused || reduced || !frame)) draw(); }
    function tick(time) {
      frame = 0;
      if (disposed || paused || reduced || !visible || document.hidden) return;
      const delta = lastTime ? Math.min((time - lastTime) / 1000, .08) : 0;
      lastTime = time;
      elapsed += delta;
      if (time - lastRender >= (narrow ? 1000 / 30 : 1000 / 45)) { draw(); lastRender = time; }
      frame = requestAnimationFrame(tick);
    }
    function syncAnimation() {
      cancelAnimationFrame(frame); frame = 0; lastTime = 0;
      const run = !disposed && !paused && !reduced && visible && !document.hidden;
      stage.dataset.motion = run ? 'running' : 'paused';
      if (run) frame = requestAnimationFrame(tick);
      else if (visible && !document.hidden) renderStill();
    }
    function pause() {
      paused = !paused;
      pauseButton.setAttribute('aria-pressed', String(paused));
      const label = paused ? 'Resume network animation' : 'Pause network animation';
      pauseButton.setAttribute('aria-label', label); pauseButton.title = label;
      pauseButton.querySelector('i').className = `ti ti-player-${paused ? 'play' : 'pause'}`;
      syncAnimation();
    }
    pauseButton.addEventListener('click', pause);
    function motionChange() {
      reduced = motionQuery.matches;
      if (reduced) elapsed = Math.max(5, elapsed);
      pauseButton.hidden = reduced;
      updateCamera(true); syncAnimation();
    }
    motionQuery.addEventListener('change', motionChange);
    const visibilityObserver = new IntersectionObserver(entries => { visible = entries[0].isIntersecting; syncAnimation(); }, { threshold: .02 });
    visibilityObserver.observe(hero);
    document.addEventListener('visibilitychange', syncAnimation);
    const resizeObserver = new ResizeObserver(size); resizeObserver.observe(stage);
    document.fonts?.ready.then(() => { if (!disposed) size(); });
    const onScroll = () => {
      scroll = Math.min(1, Math.max(0, -hero.getBoundingClientRect().top / hero.clientHeight));
      if (!reduced && !paused && visible) renderStill();
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    const onPointerMove = event => {
      if (event.pointerType === 'touch') return;
      const bounds = hero.getBoundingClientRect();
      const px = (event.clientX - bounds.left) / bounds.width;
      const py = (event.clientY - bounds.top) / bounds.height;
      if (!paused && !reduced) { mouse.x = px * 2 - 1; mouse.y = py * 2 - 1; }
      if (event.target.closest('a,button,select,.scene-inspector,.site-header')) { tooltip.hidden = true; return; }
      pointer.set(px * 2 - 1, -(py * 2 - 1)); raycaster.setFromCamera(pointer, camera);
      const hit = raycaster.intersectObjects(picking, false)[0];
      tooltip.hidden = !hit;
      if (hit) {
        const info = facilities[hit.object.userData.facility];
        tooltip.textContent = `${info.label}: ${info.description}`;
        tooltip.style.left = `${Math.min(bounds.width - 225, Math.max(12, event.clientX - bounds.left + 15))}px`;
        tooltip.style.top = `${Math.max(80, Math.min(bounds.height - 70, event.clientY - bounds.top - 45))}px`;
      }
    };
    const onPointerLeave = () => { mouse.x = mouse.y = 0; tooltip.hidden = true; };
    const onPointerClick = event => {
      if (event.target.closest('a,button,select,.scene-inspector')) return;
      const bounds = hero.getBoundingClientRect();
      pointer.set((event.clientX - bounds.left) / bounds.width * 2 - 1, -(event.clientY - bounds.top) / bounds.height * 2 + 1);
      raycaster.setFromCamera(pointer, camera);
      const hit = raycaster.intersectObjects(picking, false)[0];
      if (hit) selectFacility(hit.object.userData.facility);
    };
    hero.addEventListener('pointermove', onPointerMove, { passive: true });
    hero.addEventListener('pointerleave', onPointerLeave);
    hero.addEventListener('click', onPointerClick);

    function dispose() {
      if (disposed) return;
      disposed = true; cancelAnimationFrame(frame);
      visibilityObserver.disconnect(); resizeObserver.disconnect();
      document.removeEventListener('visibilitychange', syncAnimation);
      window.removeEventListener('scroll', onScroll);
      motionQuery.removeEventListener('change', motionChange);
      pauseButton.removeEventListener('click', pause);
      hero.removeEventListener('pointermove', onPointerMove);
      hero.removeEventListener('pointerleave', onPointerLeave);
      hero.removeEventListener('click', onPointerClick);
      const geometries = new Set(); const materialSet = new Set();
      scene.traverse(object => {
        if (object.geometry) geometries.add(object.geometry);
        if (object.material) materialSet.add(object.material);
      });
      geometries.forEach(geometry => geometry.dispose());
      materialSet.forEach(mat => mat.dispose()); signTexture.dispose(); renderer.dispose();
      selectionChanged = () => {};
    }
    canvas.addEventListener('webglcontextlost', event => { event.preventDefault(); dispose(); staticFallback('context-lost'); }, { once: true });
    window.addEventListener('pagehide', event => { if (!event.persisted) dispose(); }, { once: true });
    pauseButton.hidden = reduced;
    size(); moveSelection(selectedFacility); draw();
    stage.dataset.renderer = 'webgl';
    stage.dataset.geometries = String(renderer.info.memory.geometries);
    stage.dataset.drawCalls = String(renderer.info.render.calls);
    stage.classList.add('is-ready');
    syncAnimation();
  }

  stage.dataset.renderer = 'loading';
  const schedule = () => {
    if ('requestIdleCallback' in window) window.requestIdleCallback(loadScene, { timeout: 1200 });
    else setTimeout(loadScene, 120);
  };
  if ('IntersectionObserver' in window) {
    const loader = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) { loader.disconnect(); schedule(); }
    }, { rootMargin: '100px' });
    loader.observe(stage);
  } else schedule();
})();
