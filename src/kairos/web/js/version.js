// The page's files are under /web/at/<version>/, so this file's own address says which version is open.
export const isNewer = (told, address = import.meta.url) => {
  const mine = address.match(/\/web\/at\/([^/]+)\//)?.[1];
  return Boolean(told && mine && told !== mine);
};
