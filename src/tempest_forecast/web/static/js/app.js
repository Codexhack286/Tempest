/* Page bootstrapper for Tempest UI. */
(() => {
  const page = document.body.dataset.page;
  const A = window.TempestPagesA;
  const B = window.TempestPagesB;
  const map = {
    index: () => A.initIndex(),
    overview: () => A.initOverview(),
    models: () => A.initModels(),
    forecast: () => A.initForecast(),
    rolling: () => B.initRolling(),
    data: () => B.initDataQuality(),
    protocol: () => B.initProtocol(),
    export: () => B.initExport(),
  };
  if (page && map[page]) {
    Promise.resolve(map[page]()).catch(err => {
      console.error('Tempest UI initialization error:', err);
    });
  }
})();

