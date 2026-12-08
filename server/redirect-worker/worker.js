// Domínio antigo: cada endereço de sfanalyser.com.br redireciona (301) para o mesmo caminho em mergedesk.com.br,
// o que preserva links antigos e a posição nos buscadores. O api.sfanalyser.com.br NÃO passa por aqui: continua no servidor de licenças.
export default {
  fetch(request) {
    const u = new URL(request.url);
    return Response.redirect("https://mergedesk.com.br" + u.pathname + u.search, 301);
  },
};
