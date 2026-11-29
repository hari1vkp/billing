/* Linux test-only libc guard: core tests must work with external networking denied. */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <dlfcn.h>
#include <errno.h>
#include <netdb.h>
#include <string.h>
#include <sys/socket.h>

int connect(int fd, const struct sockaddr *address, socklen_t length) {
    if (address && address->sa_family == AF_INET &&
        (ntohl(((const struct sockaddr_in *)address)->sin_addr.s_addr) >> 24) != 127) {
        errno = ENETUNREACH;
        return -1;
    }
    if (address && address->sa_family == AF_INET6 &&
        !IN6_IS_ADDR_LOOPBACK(&((const struct sockaddr_in6 *)address)->sin6_addr)) {
        errno = ENETUNREACH;
        return -1;
    }
    int (*original)(int, const struct sockaddr *, socklen_t) = dlsym(RTLD_NEXT, "connect");
    return original(fd, address, length);
}

int getaddrinfo(const char *node, const char *service, const struct addrinfo *hints, struct addrinfo **result) {
    struct in_addr ipv4;
    if (node && strcmp(node, "localhost") && strcmp(node, "::1") &&
        !(inet_pton(AF_INET, node, &ipv4) == 1 && (ntohl(ipv4.s_addr) >> 24) == 127)) {
        return EAI_AGAIN;
    }
    int (*original)(const char *, const char *, const struct addrinfo *, struct addrinfo **) = dlsym(RTLD_NEXT, "getaddrinfo");
    return original(node, service, hints, result);
}
