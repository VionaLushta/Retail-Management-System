export async function downloadInvoice(document) {
  const [{ default: pdfMake }, { default: fonts }] = await Promise.all([
    import('pdfmake/build/pdfmake.js'), import('pdfmake/build/vfs_fonts.js'),
  ]);
  pdfMake.addVirtualFileSystem(fonts);
  const definition = {
    pageSize: 'A4',
    pageMargins: [42, 40, 42, 44],
    info: { title: 'Invoice ' + document.number },
    defaultStyle: { fontSize: 10, color: '#254546' },
    content: [
      { columns: [
        { text: 'r.', width: 20, bold: true, color: '#567557' },
        { text: 'retailstudio', bold: true },
      ], margin: [0, 0, 0, 15] },
      { text: 'Invoice ' + document.number, fontSize: 23, bold: true, margin: [0, 0, 0, 16] },
      ...document.metadata.map(([label, value]) => ({ text: [{ text: label + '  ', bold: true }, value], margin: [0, 0, 0, 4] })),
      ...(document.billing.length ? [{ text: 'Bill to', bold: true, margin: [0, 14, 0, 4] }, ...document.billing] : []),
      { layout: 'lightHorizontalLines', margin: [0, 18, 0, 10], table: {
        headerRows: 1, widths: ['*', 'auto', 'auto', 'auto'],
        body: [document.columns.map(text => ({ text, bold: true })), ...document.lines.map(row => row.cells)],
      } },
      { text: 'Total  ' + document.total, alignment: 'right', fontSize: 14, bold: true, margin: [0, 6, 0, 20] },
      { text: document.notice, color: '#59726b' },
    ],
  };
  const fileName = document.number.replace(/[^a-z0-9._-]+/gi, '-');
  await new Promise(resolve => pdfMake.createPdf(definition).download('invoice-' + fileName + '.pdf', resolve));
}
